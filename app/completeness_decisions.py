"""Explicit human decisions with a snapshot of the authority they belong to."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Index, Integer, MetaData, Table, Text,
    delete, select, text, update,
)
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from .database import Base
from .hierarchy_types import MAIN_CONTENT_PART_TYPES, SUPPLEMENTARY_PART_TYPES
from .metadata.link_lifecycle import confirmed_primary_external_link
from .models import CatalogCollection, CatalogTitle


EPISODE_DECISIONS = {
    "undecided": "Bez rozhodnutí",
    "awaiting_import": "Mám / čeká na import",
    "seeking": "Sháním",
    "will_not_seek": "Nebudu shánět",
}
COLLECTION_DECISIONS = {"undecided": "Bez rozhodnutí", "not_interested": "Nebavilo / nebudu shánět"}

# This extension has an explicit offline lifecycle. Ordinary Base.metadata
# startup must not create it. Owner snapshots survive changes and deletions so
# previous decisions remain exportable. Zeroes designate a collection decision.
DECISIONS = Table(
    "completeness_decisions", MetaData(),
    Column("collection_id", Integer, primary_key=True),
    Column("title_id", Integer, primary_key=True),
    Column("episode_number", Integer, primary_key=True),
    Column("authority", Text, primary_key=True),
    Column("state", Text, nullable=False),
    CheckConstraint("collection_id > 0", name="ck_completeness_collection"),
    CheckConstraint(
        "(title_id = 0 AND episode_number = 0 AND state = 'not_interested') OR "
        "(title_id > 0 AND episode_number > 0 AND "
        "state IN ('awaiting_import', 'seeking', 'will_not_seek'))",
        name="ck_completeness_decision_scope",
    ),
)


# A second offline extension keeps H2 scope and history out of the D2 workflow.
# There are no foreign keys so revoked/stale evidence survives catalogue edits.
AUTHORITIES = Table(
    "completeness_authorities", MetaData(),
    Column("id", Integer, primary_key=True),
    Column("collection_id", Integer, nullable=False),
    Column("title_id", Integer, nullable=False),
    Column("parent_authority", Text, nullable=False),
    Column("subject_key", Text),
    Column("subject_authority", Text),
    Column("reason", Text),
    Column("active", Boolean, nullable=False),
    CheckConstraint("collection_id > 0 AND title_id > 0", name="ck_completeness_authority_owner"),
    CheckConstraint("active IN (0, 1)", name="ck_completeness_authority_active"),
    CheckConstraint(
        "(subject_key IS NULL AND subject_authority IS NULL AND reason IS NOT NULL "
        "AND length(trim(reason)) BETWEEN 1 AND 300) OR "
        "(subject_key IS NOT NULL AND subject_authority IS NOT NULL AND reason IS NULL)",
        name="ck_completeness_authority_kind",
    ),
)
Index(
    "ux_completeness_active_manual", AUTHORITIES.c.collection_id, AUTHORITIES.c.title_id,
    unique=True, sqlite_where=AUTHORITIES.c.active & AUTHORITIES.c.subject_key.is_(None),
)
Index(
    "ux_completeness_active_coverage", AUTHORITIES.c.subject_key,
    unique=True, sqlite_where=AUTHORITIES.c.active & AUTHORITIES.c.subject_key.is_not(None),
)
OFFLINE_EXTENSIONS = {table.name: table for table in (DECISIONS, AUTHORITIES)}


def extension_columns_match(table, rows) -> bool:
    positions = {column.name: index for index, column in enumerate(table.primary_key, 1)}
    expected = [
        (column.name, str(column.type), int(not column.nullable), positions.get(column.name, 0))
        for column in table.columns
    ]
    return [(row[1], row[2], row[3], row[5]) for row in rows] == expected


def known_application_tables(tables, table_info) -> bool:
    """Exact v9 tables, with any installed offline extensions."""
    baseline = set(Base.metadata.tables)
    return tables - OFFLINE_EXTENSIONS.keys() == baseline and all(
        extension_columns_match(OFFLINE_EXTENSIONS[name], table_info(name))
        for name in tables & OFFLINE_EXTENSIONS.keys()
    )


@dataclass(frozen=True)
class AuthorityDecision:
    id: int
    collection_id: int
    title_id: int
    parent_authority: str
    subject_key: str | None
    subject_authority: str | None
    reason: str | None

    @property
    def owner(self) -> tuple[int, int]:
        return self.collection_id, self.title_id


def authorities_installed(session: Session) -> bool:
    return _installed(session, AUTHORITIES.name)


def load_authorities(session: Session) -> tuple[AuthorityDecision, ...] | None:
    if not authorities_installed(session):
        return None
    rows = session.execute(select(
        AUTHORITIES.c.id, AUTHORITIES.c.collection_id, AUTHORITIES.c.title_id,
        AUTHORITIES.c.parent_authority, AUTHORITIES.c.subject_key,
        AUTHORITIES.c.subject_authority, AUTHORITIES.c.reason,
    ).where(AUTHORITIES.c.active).order_by(AUTHORITIES.c.id))
    return tuple(AuthorityDecision(**row) for row in rows.mappings())


def save_authority(
    session: Session, *, owner: tuple[int, int], parent_authority: str,
    subject_key: str | None = None, subject_authority: str | None = None,
    reason: str | None = None,
) -> None:
    collection_id, title_id = owner
    values = dict(
        collection_id=collection_id, title_id=title_id, parent_authority=parent_authority,
        subject_key=subject_key, subject_authority=subject_authority, reason=reason,
    )
    active = (
        AUTHORITIES.c.active,
        AUTHORITIES.c.collection_id == collection_id,
        AUTHORITIES.c.title_id == title_id,
        AUTHORITIES.c.subject_key == subject_key,
    )
    existing = session.execute(select(AUTHORITIES).where(*active)).mappings().one_or_none()
    if existing is not None and all(existing[name] == value for name, value in values.items()):
        return
    session.execute(update(AUTHORITIES).where(*active).values(active=False))
    if subject_key is not None or reason is not None:
        session.execute(AUTHORITIES.insert().values(**values, active=True))


def active_coverage_reservation(session: Session, subject_key: str) -> tuple[int, int, int] | None:
    row = session.execute(select(
        AUTHORITIES.c.id, AUTHORITIES.c.collection_id, AUTHORITIES.c.title_id,
    ).where(
        AUTHORITIES.c.subject_key == subject_key, AUTHORITIES.c.active,
    )).one_or_none()
    return tuple(row) if row is not None else None


def revoke_authority(session: Session, *, decision_id: int, owner: tuple[int, int]) -> None:
    session.execute(update(AUTHORITIES).where(
        AUTHORITIES.c.id == decision_id, AUTHORITIES.c.active,
        AUTHORITIES.c.collection_id == owner[0], AUTHORITIES.c.title_id == owner[1],
    ).values(active=False))


def retire_title_authorities(session: Session, title: CatalogTitle) -> None:
    if title.catalog_collection_id is not None and authorities_installed(session):
        session.execute(update(AUTHORITIES).where(
            AUTHORITIES.c.collection_id == title.catalog_collection_id,
            AUTHORITIES.c.title_id == title.id,
            AUTHORITIES.c.active,
        ).values(active=False))


def _timestamp(value):
    return value.isoformat() if value is not None else None


def _collection_identity(collection: CatalogCollection) -> dict:
    return {
        "version": 1,
        "collection_id": collection.id,
        "collection_created_at": _timestamp(collection.created_at),
        "collection_root": collection.relative_root_path,
    }


def collection_authority(collection: CatalogCollection) -> str:
    identity = _collection_identity(collection)
    members = []
    for title in sorted(collection.titles, key=lambda member: member.id):
        if title.effective_part_type not in MAIN_CONTENT_PART_TYPES:
            continue
        link = confirmed_primary_external_link(title)
        members.append({
            "title_id": title.id,
            "created_at": _timestamp(title.created_at),
            "part_type": title.effective_part_type,
            "season": title.effective_season_number,
            "part": title.effective_part_number,
            "metadata": [link.provider, link.external_id, link.id, _timestamp(link.verified_at)]
            if link is not None else None,
        })
    identity["members"] = members
    return json.dumps(identity, sort_keys=True, separators=(",", ":"))


def collection_decision_authority_matches(stored: str, current: str) -> bool:
    if stored == current:
        return True
    try:
        snapshot = json.loads(stored)
        snapshot["members"] = [
            member for member in snapshot["members"]
            if member["part_type"] not in SUPPLEMENTARY_PART_TYPES
        ]
    except (ValueError, KeyError, TypeError):
        return False
    return json.dumps(snapshot, sort_keys=True, separators=(",", ":")) == current


def episode_authority(title: CatalogTitle, expected: int) -> str:
    link = confirmed_primary_external_link(title)
    authority = _collection_identity(title.collection)
    authority.update(
        title_id=title.id,
        title_created_at=_timestamp(title.created_at),
        provider=link.provider,
        external_id=link.external_id,
        link_id=link.id,
        link_verified_at=_timestamp(link.verified_at),
        metadata_format=title.metadata_record.format,
        metadata_updated_at=_timestamp(title.metadata_record.metadata_updated_at),
        expected=expected,
        part_type=title.effective_part_type,
        season=title.effective_season_number,
        part=title.effective_part_number,
        hierarchy_manual=title.hierarchy_manual_override,
        hierarchy_verified_at=_timestamp(title.hierarchy_verified_at),
        numbering_mode=title.numbering_mode,
        numbering_manual=title.numbering_manual,
        numbering_verified_at=_timestamp(title.numbering_verified_at),
        episode_start_offset=title.episode_start_offset,
        episode_start=title.episode_start,
        episode_end=title.episode_end,
        episode_filename_pattern=title.episode_filename_pattern,
    )
    return json.dumps(authority, sort_keys=True, separators=(",", ":"))


def _installed(session: Session, table_name: str) -> bool:
    return session.scalar(text(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = :name"
    ), {"name": table_name}) == 1


def decisions_installed(session: Session) -> bool:
    return _installed(session, DECISIONS.name)


def carry_episode_decisions(
    session: Session, title: CatalogTitle, expected: int, updated_at: datetime,
) -> None:
    """Keep decisions for the exact prior snapshot during a cosmetic refresh."""
    if title.catalog_collection_id is None or not decisions_installed(session):
        return
    previous = episode_authority(title, expected)
    snapshot = json.loads(previous)
    # SQLite stores DateTime without a timezone.
    snapshot["metadata_updated_at"] = _timestamp(updated_at.replace(tzinfo=None))
    current = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    session.execute(update(DECISIONS).where(
        DECISIONS.c.collection_id == title.catalog_collection_id,
        DECISIONS.c.title_id == title.id,
        DECISIONS.c.authority == previous,
    ).values(authority=current))


def load_collection_decisions(
    session: Session, authorities: dict[int, str],
) -> dict[int, str]:
    if not authorities:
        return {}
    rows = session.execute(select(
        DECISIONS.c.collection_id, DECISIONS.c.authority, DECISIONS.c.state,
    ).where(
        DECISIONS.c.collection_id.in_(authorities),
        DECISIONS.c.title_id == 0,
    ))
    return {
        collection_id: state for collection_id, authority, state in rows
        if collection_decision_authority_matches(authority, authorities[collection_id])
    }


def load_episode_decisions(
    session: Session, *, collection_id: int, title_id: int, authority: str,
    numbers: tuple[int, ...],
) -> dict[int, str]:
    if not numbers:
        return {}
    return dict(session.execute(select(DECISIONS.c.episode_number, DECISIONS.c.state).where(
        DECISIONS.c.collection_id == collection_id,
        DECISIONS.c.title_id == title_id,
        DECISIONS.c.authority == authority,
        DECISIONS.c.episode_number.in_(numbers),
    )).all())


def save_decision(
    session: Session, *, collection_id: int, title_id: int, episode_number: int,
    authority: str, state: str,
) -> None:
    key = dict(collection_id=collection_id, title_id=title_id,
               episode_number=episode_number, authority=authority)
    scope = (
        DECISIONS.c.collection_id == collection_id,
        DECISIONS.c.title_id == title_id,
        DECISIONS.c.episode_number == episode_number,
    )
    if state != "undecided":
        session.execute(insert(DECISIONS).values(**key, state=state).on_conflict_do_update(
            index_elements=list(DECISIONS.primary_key.columns), set_={"state": state},
        ))
    else:
        matching = [authority]
        if title_id == 0:
            matching = [
                stored for stored in session.scalars(select(DECISIONS.c.authority).where(*scope))
                if collection_decision_authority_matches(stored, authority)
            ]
        session.execute(delete(DECISIONS).where(*scope, DECISIONS.c.authority.in_(matching)))
