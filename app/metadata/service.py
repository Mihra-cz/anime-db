from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.completeness_decisions import carry_episode_decisions, retire_title_authorities
from app.hierarchy_evaluation import finalize_hierarchy_write
from app.models import CatalogTitle, ExternalTitleLink, MetadataCandidate, TitleMetadata
from app.numbering import recalculate_title_numbering
from app.hierarchy import parse_explicit_part

from .link_lifecycle import (
    activate_external_title_link, active_primary_external_link_clause, confirmed_primary_external_link,
    supersede_external_title_link, unlink_external_title_link,
)
from .providers.base import MetadataProvider, ProviderTitleMetadata


_PARENTHESIZED_INTERNAL_CODE = re.compile(
    r"\s*\([A-Z]\d{2}(?:-[A-Z]\d{2})?\)\s*$", re.IGNORECASE
)
_TRAILING_INTERNAL_CODE = re.compile(
    r"\s+[A-Z]\d{2}(?:-[A-Z]\d{2})?\s*$", re.IGNORECASE
)
_TRAILING_LANGUAGE_MARK = re.compile(
    r"\s+(?:cz-xx%|cz-sk|sk-cz|cz|sk)\s*$", re.IGNORECASE
)


def normalize_metadata_search_query(local_title: str) -> str:
    """Remove only recognized trailing library annotations for a search default."""
    original = (local_title or "").strip()
    cleaned = original
    while cleaned:
        previous = cleaned
        cleaned = _TRAILING_LANGUAGE_MARK.sub("", cleaned).rstrip()
        cleaned = _PARENTHESIZED_INTERNAL_CODE.sub("", cleaned).rstrip()
        cleaned = _TRAILING_INTERNAL_CODE.sub("", cleaned).rstrip()
        if cleaned == previous:
            break
    return cleaned if len(cleaned) >= 2 else original


def default_metadata_search_query(title: CatalogTitle) -> str:
    local_name = normalize_metadata_search_query(title.local_title)
    if parse_explicit_part(title.local_title) is None:
        return local_name

    # A purely structural folder name is not a useful metadata title. Prefer a
    # real, already known title for this specific part and only then fall back
    # to the collection identity. Hierarchy labels deliberately do not
    # participate in the search query.
    metadata = title.metadata_record
    specific_names = (
        title.manual_display_title,
        metadata.title_romaji if metadata else None,
        metadata.title_english if metadata else None,
        metadata.title_native if metadata else None,
        metadata.display_title if metadata else None,
    )
    for specific_name in specific_names:
        if specific_name and (query := normalize_metadata_search_query(specific_name)):
            return query
    if title.collection:
        return normalize_metadata_search_query(title.collection.local_title)
    return local_name


class MetadataConflictError(RuntimeError):
    pass


class MetadataLockedError(RuntimeError):
    pass


class _PlainTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored_depth = 0

    def handle_data(self, data: str) -> None:
        if not self.ignored_depth:
            self.parts.append(data)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style"}:
            self.ignored_depth += 1
            return
        if tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.ignored_depth:
            self.ignored_depth -= 1


def sanitize_description(value: str | None) -> str | None:
    if not value:
        return None
    parser = _PlainTextParser()
    parser.feed(value)
    parser.close()
    lines = (" ".join(line.split()) for line in unescape("".join(parser.parts)).splitlines())
    cleaned = "\n".join(line for line in lines if line)
    return cleaned or None


def preferred_display_title(title: CatalogTitle, data: ProviderTitleMetadata | None) -> str:
    return (
        title.manual_display_title
        or (data.title_english if data else None)
        or (data.title_romaji if data else None)
        or (data.title_native if data else None)
        or title.local_title
    )


def _same_metadata_scope(metadata: TitleMetadata | None, data: ProviderTitleMetadata) -> bool:
    return (
        metadata is not None
        and (metadata.metadata_provider, metadata.metadata_external_id, metadata.episode_count,
             metadata.format, metadata.status)
        == (data.provider, data.external_id, data.episode_count, data.format, data.status)
    )


def _next_revision(now: datetime, previous: datetime | None) -> datetime:
    # SQLite persists wall-clock timestamps without the timezone. Keep revisions
    # distinct even if a repeated update supplies the same or an earlier time.
    if previous is not None and now.replace(tzinfo=None) <= previous.replace(tzinfo=None):
        return previous + timedelta(microseconds=1)
    return now


def _write_metadata(
    session: Session, title: CatalogTitle, data: ProviderTitleMetadata, now: datetime,
    *, new_verification: bool = False,
) -> TitleMetadata:
    metadata = session.get(TitleMetadata, title.id)
    updated_at = _next_revision(now, metadata.metadata_updated_at if metadata is not None else None)
    link = confirmed_primary_external_link(title)
    if new_verification or (link is not None and not _same_metadata_scope(metadata, data)):
        retire_title_authorities(session, title)
    elif (
        title.metadata_status == "linked_manual"
        and link is not None and (link.provider, link.external_id) == (data.provider, data.external_id)
        and data.episode_count and data.episode_count > 0 and data.status == "FINISHED"
    ):
        carry_episode_decisions(session, title, data.episode_count, updated_at)
    is_same_source = bool(
        metadata
        and metadata.metadata_provider == data.provider
        and metadata.metadata_external_id == data.external_id
    )
    if metadata is None:
        metadata = TitleMetadata(catalog_title_id=title.id, display_title=title.local_title)
        session.add(metadata)
    metadata.display_title = preferred_display_title(title, data)
    metadata.title_romaji = data.title_romaji
    metadata.title_english = data.title_english
    metadata.title_native = data.title_native
    metadata.description = sanitize_description(data.description)
    metadata.release_year = data.release_year
    metadata.season = data.season
    metadata.format = data.format
    metadata.status = data.status
    metadata.episode_count = data.episode_count
    metadata.episode_duration_minutes = data.episode_duration_minutes
    metadata.genres_json = json.dumps(data.genres, ensure_ascii=False)
    metadata.tags_json = json.dumps(data.tags, ensure_ascii=False)
    metadata.synonyms_json = json.dumps(data.synonyms, ensure_ascii=False)
    metadata.country_of_origin = data.country_of_origin
    metadata.is_adult = data.is_adult
    metadata.metadata_provider = data.provider
    metadata.metadata_external_id = data.external_id
    metadata.cover_image_url = data.cover_image_url
    metadata.metadata_fetched_at = metadata.metadata_fetched_at if is_same_source else now
    metadata.metadata_updated_at = updated_at
    return metadata


def _numbering_evidence(
    session: Session,
    title: CatalogTitle,
) -> tuple[bool, int | None]:
    metadata = session.get(TitleMetadata, title.id)
    return metadata is not None, metadata.episode_count if metadata is not None else None


def _finalize_numbering_evidence_change(
    session: Session,
    title: CatalogTitle,
    before: tuple[bool, int | None],
) -> None:
    """Finish only projections that depend on metadata presence or episode count."""
    session.flush()
    session.expire(title, ["metadata_record"])
    after = _numbering_evidence(session, title)
    if after == before:
        return
    if title.collection is not None:
        finalize_hierarchy_write([title.collection])
    else:
        recalculate_title_numbering(
            title,
            list(title.videos),
            external_linked=after[0],
        )
    session.flush()


def confirm_anilist_candidate(
    session: Session,
    title: CatalogTitle,
    external_id: str,
    provider: MetadataProvider,
    *,
    confirm_conflict: bool = False,
    confirm_locked: bool = False,
    candidate_id: int | None = None,
    now: datetime | None = None,
) -> ExternalTitleLink:
    candidate = None
    if candidate_id is not None:
        candidate = session.scalar(select(MetadataCandidate).where(
            MetadataCandidate.id == candidate_id,
            MetadataCandidate.catalog_title_id == title.id,
            MetadataCandidate.provider == "anilist",
        ))
        if candidate is None or candidate.external_id != str(external_id).strip():
            raise ValueError("Kandidát pro tento titul nebyl nalezen.")
    data = provider.fetch_title(external_id)
    if data.provider != "anilist" or data.external_id != str(int(external_id)):
        raise ValueError("AniList vrátil neočekávanou identitu titulu.")
    current_primary = session.scalar(select(ExternalTitleLink).where(
        ExternalTitleLink.catalog_title_id == title.id,
        active_primary_external_link_clause(),
    ))
    if title.metadata_locked and current_primary and not confirm_locked:
        raise MetadataLockedError(
            "Metadata jsou zamknutá; jejich opětovné potvrzení nebo změnu vazby "
            "je nutné výslovně potvrdit."
        )
    conflicting = session.scalar(select(ExternalTitleLink).where(
        ExternalTitleLink.provider == "anilist",
        ExternalTitleLink.external_id == data.external_id,
        active_primary_external_link_clause(),
        ExternalTitleLink.catalog_title_id != title.id,
    ))
    if conflicting and not confirm_conflict:
        raise MetadataConflictError(
            "Toto AniList ID je už primární vazbou jiného lokálního titulu. "
            "Potvrďte vědomé použití stejného externího ID."
        )
    numbering_before = _numbering_evidence(session, title)
    timestamp = now or datetime.now(timezone.utc)
    # Reuse the title's existing row for this identity (historical or not) so
    # re-selecting it reactivates the same evidence instead of duplicating it.
    link = session.scalar(select(ExternalTitleLink).where(
        ExternalTitleLink.catalog_title_id == title.id,
        ExternalTitleLink.provider == "anilist",
        ExternalTitleLink.external_id == data.external_id,
    ))
    same_verified_scope = (
        title.metadata_status == "linked_manual"
        and link is not None and link is confirmed_primary_external_link(title)
        and _same_metadata_scope(title.metadata_record, data)
    )
    for previous in session.scalars(select(ExternalTitleLink).where(
        ExternalTitleLink.catalog_title_id == title.id,
        ExternalTitleLink.is_primary.is_(True),
    )):
        if previous is not link:
            supersede_external_title_link(previous)
    # The partial unique primary index must be free before the new primary.
    session.flush()
    if link is None:
        link = ExternalTitleLink(
            provider="anilist", external_id=data.external_id, match_method="manual_search",
        )
        title.external_links.append(link)
    link.external_url = data.site_url
    link.match_score = candidate.match_score if candidate else None
    link.match_method = "manual_search"
    activate_external_title_link(link)
    link.is_manual = True
    if not same_verified_scope:
        link.verified_at = _next_revision(timestamp, link.verified_at)
    title.preferred_metadata_provider = "anilist"
    title.preferred_external_id = data.external_id
    title.metadata_status = "linked_manual"
    _write_metadata(session, title, data, timestamp, new_verification=not same_verified_scope)
    if candidate is None:
        candidate = session.scalar(select(MetadataCandidate).where(
            MetadataCandidate.catalog_title_id == title.id,
            MetadataCandidate.provider == "anilist",
            MetadataCandidate.external_id == data.external_id,
        ))
    if candidate is not None:
        candidate.confirmed_at = timestamp
    _finalize_numbering_evidence_change(session, title, numbering_before)
    return link


def refresh_title_metadata(
    session: Session, title: CatalogTitle, provider: MetadataProvider,
    *, now: datetime | None = None,
) -> TitleMetadata:
    if title.metadata_locked:
        raise MetadataLockedError("Metadata jsou zamknutá. Před aktualizací je odemkněte.")
    link = session.scalar(select(ExternalTitleLink).where(
        ExternalTitleLink.catalog_title_id == title.id,
        active_primary_external_link_clause(),
    ))
    if link is None or link.provider != "anilist":
        raise ValueError("Titul nemá primární AniList vazbu.")
    data = provider.fetch_title(link.external_id)
    if data.external_id != link.external_id:
        raise ValueError("AniList vrátil neočekávanou identitu titulu.")
    numbering_before = _numbering_evidence(session, title)
    timestamp = now or datetime.now(timezone.utc)
    link.external_url = data.site_url
    metadata = _write_metadata(session, title, data, timestamp)
    _finalize_numbering_evidence_change(session, title, numbering_before)
    return metadata


def unlink_title_metadata(session: Session, title: CatalogTitle) -> None:
    numbering_before = _numbering_evidence(session, title)
    if confirmed_primary_external_link(title) is not None:
        retire_title_authorities(session, title)
    # Only the current authority becomes unlinked; older superseded, unlinked
    # and legacy rows keep their own lifecycle as preserved evidence.
    for link in session.scalars(select(ExternalTitleLink).where(
        ExternalTitleLink.catalog_title_id == title.id,
        active_primary_external_link_clause(),
    )):
        unlink_external_title_link(link)
    if metadata := session.get(TitleMetadata, title.id):
        title.metadata_record = None
        session.delete(metadata)
    title.preferred_metadata_provider = None
    title.preferred_external_id = None
    title.metadata_status = "unlinked"
    _finalize_numbering_evidence_change(session, title, numbering_before)


def set_manual_display_title(session: Session, title: CatalogTitle, value: str) -> None:
    normalized = value.strip()
    if len(normalized) > 200:
        raise ValueError("Ruční zobrazovaný název může mít nejvýše 200 znaků.")
    title.manual_display_title = normalized or None
    metadata = session.get(TitleMetadata, title.id)
    if metadata:
        data = ProviderTitleMetadata(
            provider=metadata.metadata_provider or "anilist",
            external_id=metadata.metadata_external_id or "",
            title_romaji=metadata.title_romaji, title_english=metadata.title_english,
            title_native=metadata.title_native,
        )
        metadata.display_title = preferred_display_title(title, data)
