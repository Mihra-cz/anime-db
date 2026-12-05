"""Explicit human decisions with a snapshot of the authority they belong to."""
from __future__ import annotations

import json

from sqlalchemy import CheckConstraint, Column, Integer, MetaData, Table, Text, delete, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from .database import Base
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


def decision_columns_match(rows) -> bool:
    positions = {column.name: index for index, column in enumerate(DECISIONS.primary_key, 1)}
    expected = [
        (column.name, str(column.type), int(not column.nullable), positions.get(column.name, 0))
        for column in DECISIONS.columns
    ]
    return [(row[1], row[2], row[3], row[5]) for row in rows] == expected


def known_application_tables(tables, decision_table_info) -> bool:
    """Exact v9 tables, optionally with the well-formed offline D2 extension.

    ``decision_table_info`` returns ``PRAGMA table_info`` rows and is only
    consulted when the extension is present.
    """
    baseline = set(Base.metadata.tables)
    if tables == baseline:
        return True
    return tables == baseline | {DECISIONS.name} and decision_columns_match(decision_table_info())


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


def decisions_installed(session: Session) -> bool:
    return session.scalar(text(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = :name"
    ), {"name": DECISIONS.name}) == 1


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
        if authorities[collection_id] == authority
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
    if state != "undecided":
        session.execute(insert(DECISIONS).values(**key, state=state).on_conflict_do_update(
            index_elements=list(DECISIONS.primary_key.columns), set_={"state": state},
        ))
    else:
        session.execute(delete(DECISIONS).where(
            *(DECISIONS.c[column] == value for column, value in key.items()),
        ))
