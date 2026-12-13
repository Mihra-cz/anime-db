"""Read-only coverage of standard episodes within the persisted catalogue."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from time import monotonic

from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, joinedload, load_only, selectinload, subqueryload

from .catalog import (
    catalog_collection_display_title, catalog_title_display_title,
    catalog_title_series_label, detect_episode_number, effective_external_subtitle_language,
    natural_sort_key, normalize_search_query,
)
from .completeness_authority import (
    AppliedCoverage, CoverageChoice, parent_authority, supplementary_choices,
)
from .completeness_decisions import (
    AuthorityDecision, collection_authority, episode_authority, load_authorities,
)
from .external_subtitle_compatibility import build_video_external_subtitle_states
from .hierarchy_evaluation import HierarchyIssueCode, evaluate_collection_hierarchy
from .hierarchy_types import MAIN_CONTENT_PART_TYPES
from .manual_split import evaluate_persisted_manual_split, has_persisted_manual_split_selector
from .media_check import build_media_check_evaluation
from .metadata.link_lifecycle import (
    active_primary_external_link_clause, confirmed_primary_external_link,
)
from .models import (
    CatalogCollection, CatalogTitle, ExternalSubtitle, ExternalSubtitleCompatibility,
    TitleMetadata, Video,
)
from .numbering import (
    PART_LOCAL_NUMBERING_MODE, DuplicateRelationState, duplicate_relation_state,
    effective_video_numbering, logical_episode_partitions,
)
from .supplementary import incomplete_representation_segments
from .title_order import catalog_title_sort_key


PAGE_SIZE = 50
_CACHE_KEY = "completeness_inventory"
_CACHE_SECONDS = 30
SERIES_FORMATS = frozenset({"TV", "TV_SHORT", "ONA"})
SCOPE_ISSUES = frozenset({
    HierarchyIssueCode.AMBIGUOUS_SPLIT_SEASON,
    HierarchyIssueCode.FILENAME_SEASON_CONFLICT,
    HierarchyIssueCode.GENERIC_STRUCTURAL_TYPE,
    HierarchyIssueCode.INCOMPLETE_MANUAL_SNAPSHOT,
    HierarchyIssueCode.LEGACY_UNLOCALIZED_REVIEW_STATE,
    HierarchyIssueCode.LONG_FLAT_SERIES,
    HierarchyIssueCode.MANUAL_SPLIT_CONFLICT,
    HierarchyIssueCode.MANUAL_SPLIT_UNMATCHED,
    HierarchyIssueCode.MISSING_PART_NUMBER,
    HierarchyIssueCode.RELATED_NAMED_CHILD,
})


@dataclass(frozen=True)
class CompletenessRow:
    title_id: int
    collection_id: int
    name: str
    scope: str
    part_name: str
    expected: int | None
    available: int
    missing_ranges: tuple[range, ...] | None
    collection_authority: str
    authority: str | None
    review: tuple[str, ...]
    metadata_review: bool
    hierarchy_review: bool
    search_values: tuple[str, ...]
    episode_lanes: tuple[tuple[tuple[int, ...], ...], ...]
    czsk_available: int = 0
    czsk_missing: int = 0
    czsk_uncertain: int = 0
    standard_expected: int | None = None
    highest_standard: int = 0
    authority_token: str | None = None
    manual_reason: str | None = None
    coverage_choices: tuple[CoverageChoice, ...] = ()
    coverage: tuple[AppliedCoverage, ...] = ()
    stale_authorities: tuple[AuthorityDecision, ...] = ()

    @property
    def metadata_covered(self) -> int:
        return self.available + len(self.coverage)

    @property
    def status(self) -> str:
        return "complete" if self.manual_reason else self.automatic_status

    @property
    def automatic_status(self) -> str:
        if self.missing_ranges is None:
            return "review"
        return "incomplete" if self.missing_ranges else "complete"

    @property
    def missing(self) -> tuple[str, ...] | None:
        if self.missing_ranges is None:
            return None
        return tuple(
            f"E{gap.start:02d}" if len(gap) == 1 else f"E{gap.start:02d}–E{gap.stop - 1:02d}"
            for gap in self.missing_ranges
        )

    @property
    def missing_count(self) -> int:
        return sum(map(len, self.missing_ranges or ()))


@dataclass(frozen=True)
class CompletenessSection:
    rows: tuple[CompletenessRow, ...]
    page: int
    total_pages: int
    total: int


@dataclass(frozen=True)
class CompletenessPage:
    missing: CompletenessSection
    other: CompletenessSection
    query: str
    episodes_missing: int

    @property
    def rows(self) -> tuple[CompletenessRow, ...]:
        return self.missing.rows + self.other.rows

    @property
    def total(self) -> int:
        return self.missing.total + self.other.total


@dataclass(frozen=True)
class CompletenessSummary:
    episodes_missing: int
    incomplete_parts: int
    review_parts: int


def completeness_summary(rows: tuple[CompletenessRow, ...]) -> CompletenessSummary:
    return CompletenessSummary(
        episodes_missing=sum(
            row.missing_count for row in rows if row.status == "incomplete"
        ),
        incomplete_parts=sum(row.status == "incomplete" for row in rows),
        review_parts=sum(row.status == "review" for row in rows),
    )


def _provider_scope(title: CatalogTitle) -> tuple[str, str] | None:
    link = confirmed_primary_external_link(title)
    if link is not None:
        return link.provider, link.external_id
    return None


def _expected_count(
    title: CatalogTitle, provider_scope: tuple[str, str] | None,
    provider_uses: Counter[tuple[str, str]],
) -> tuple[int | None, str | None]:
    metadata = title.metadata_record
    if title.metadata_status != "linked_manual" or provider_scope is None:
        return None, "Chybí potvrzená primární vazba metadat."
    if provider_uses[provider_scope] > 1:
        return None, "Stejný záznam metadat je potvrzen pro více částí."
    if metadata is None or (
        metadata.metadata_provider, metadata.metadata_external_id
    ) != provider_scope:
        return None, "Uložená metadata neodpovídají potvrzené vazbě."
    if metadata.format not in SERIES_FORMATS:
        return None, "Formát metadat nepotvrzuje rozsah standardních epizod."
    if not metadata.episode_count or metadata.episode_count < 1:
        return None, "Potvrzená metadata nemají očekávaný počet epizod."
    return metadata.episode_count, None


def _scope_reasons(
    collection: CatalogCollection, titles: list[CatalogTitle], videos: list[Video],
    episode_candidates: set[Video],
) -> dict[int, list[str]]:
    reasons: dict[int, list[str]] = defaultdict(list)
    by_season: dict[int, list[CatalogTitle]] = defaultdict(list)
    for title in titles:
        season = title.effective_season_number
        part = title.effective_part_number
        if season is None or season < 1:
            reasons[title.id].append("Rozsah sezóny není jednoznačný.")
        else:
            by_season[season].append(title)
        if title.effective_part_type in {"part", "cour"} or part is not None:
            if (
                part is None or part < 1
                or title.numbering_mode != PART_LOCAL_NUMBERING_MODE
                or not title.numbering_manual
                or title.episode_start_offset is None
                or title.episode_start_offset < 0
            ):
                reasons[title.id].append("Část nemá potvrzené číslování uvnitř Part.")
        elif title.numbering_mode in {"mixed", PART_LOCAL_NUMBERING_MODE}:
            reasons[title.id].append("Číslování neodpovídá samostatné sezóně.")
    for siblings in by_season.values():
        parts = [title.effective_part_number for title in siblings]
        if len(parts) > 1 and (None in parts or len(set(parts)) != len(parts)):
            for title in siblings:
                reasons[title.id].append("Rozsahy částí stejné sezóny se překrývají.")

    hierarchy = evaluate_collection_hierarchy(collection, videos, include_complete_numbering=False)
    for issue in hierarchy.blocking_issues:
        if issue.code not in SCOPE_ISSUES or (
            issue.videos and episode_candidates.isdisjoint(issue.videos)
        ):
            continue
        affected = (issue.catalog_title,) if issue.catalog_title else issue.related_catalog_titles
        affected_ids = {title.id for title in affected or titles}
        if issue.code == HierarchyIssueCode.MANUAL_SPLIT_CONFLICT:
            affected_ids.update(video.catalog_title_id for video in issue.videos)
        for title_id in affected_ids - {None}:
            reasons[title_id].append(issue.message)

    if any(has_persisted_manual_split_selector(title) for title in collection.titles):
        decisions = evaluate_persisted_manual_split(collection, videos).decisions
        for decision in decisions:
            target = decision.target_catalog_title
            current = decision.video.catalog_title
            if decision.video in episode_candidates and target is not None and target is not current:
                for title in (target, current):
                    if title is not None:
                        reasons[title.id].append("Uložené přiřazení videa je v rozporu s ručním výběrem.")
    return reasons


def _missing_ranges(expected: int, available: set[int]) -> tuple[range, ...]:
    """The compact gap intervals also support per-episode membership and paging."""
    boundaries = (0, *sorted(available), expected + 1)
    return tuple(
        range(previous + 1, current)
        for previous, current in zip(boundaries, boundaries[1:])
        if current > previous + 1
    )


def _subtitle_coverage(
    episodes: tuple[tuple[tuple[Video, ...], ...], ...], videos: list[Video],
) -> Counter[str]:
    if not episodes:
        return Counter()
    states = build_video_external_subtitle_states(videos)
    known_videos = {video.id: video for video in videos}
    coverage = {}
    for video in {video for lanes in episodes for lane in lanes for video in lane}:
        state = states[video.id]
        evaluation = build_media_check_evaluation(
            video, external_subtitle_state=state, known_videos=known_videos,
        )
        if evaluation.factual.has_cs_or_sk:
            coverage[video] = "available"
        elif (
            evaluation.factual.has_unknown_subtitle_language
            or evaluation.has_unknown_cs_sk_candidate
            or any(
                effective_external_subtitle_language(subtitle) == "unknown"
                for subtitle in state.unknown_candidate_subtitles
            )
        ):
            coverage[video] = "uncertain"
        else:
            coverage[video] = "missing"

    totals: Counter[str] = Counter()
    for lanes in episodes:
        lane_states = [{coverage[video] for video in lane} for lane in lanes]
        if {"available"} in lane_states:
            totals["available"] += 1
        elif any("missing" not in lane for lane in lane_states):
            totals["uncertain"] += 1
        else:
            totals["missing"] += 1
    return totals


def _build_row(
    title: CatalogTitle, name: str, scope: str, part_name: str, collection_key: str,
    videos: list[Video], episode_candidates: set[Video],
    scope_reasons: list[str], collection_identity_reasons: list[str],
    provider_scope: tuple[str, str] | None, provider_uses: Counter[tuple[str, str]],
    authority_token: str | None, choices: tuple[CoverageChoice, ...],
    decisions: list[AuthorityDecision],
) -> CompletenessRow:
    hierarchy_reasons = [*scope_reasons, *collection_identity_reasons]
    considered = [video for video in videos if video in episode_candidates]
    detections = {video: detect_episode_number(video.filename) for video in considered}
    known_videos = {video.id: video for video in videos}
    usable = []
    conflicting_media_parts: set[Video] = set()
    for video in considered:
        detection = detections[video]
        if (
            not title.numbering_manual
            and video.episode_number_manual_override is None
            and detection.is_standard
            and video.season_episode_number is not None
            and video.season_episode_number != detection.number
        ):
            hierarchy_reasons.append("Převod zdrojového číslování na canonical epizody není potvrzen.")
        relation = duplicate_relation_state(video, known_videos=known_videos)
        variant = video.video_variant_group
        if relation in {DuplicateRelationState.INVALID, DuplicateRelationState.UNKNOWN}:
            hierarchy_reasons.append("Platnost potvrzené duplicity nelze ověřit.")
        elif video.video_variant_group_id is not None and (
            variant is None or variant.catalog_title_id != title.id
        ):
            hierarchy_reasons.append("Varianta nepatří do této části.")
        else:
            usable.append(video)
            if relation == DuplicateRelationState.VALID:
                primary = video.duplicate_of
                if (
                    video.media_part_number is not None
                    and primary.media_part_number is not None
                    and video.media_part_number != primary.media_part_number
                ):
                    conflicting_media_parts.add(primary)

    partitions = logical_episode_partitions(usable, catalog_title=title, detections=detections)
    represented = {video for partition in partitions for video in partition.videos}
    if any(
        video not in represented and video.duplicate_of_video_id is None
        for video in usable
    ):
        hierarchy_reasons.append("Alespoň jedno video nemá jednoznačnou identitu epizody.")

    episodes: dict[int, list[tuple[Video, ...]]] = {}
    seen_numbers: set[int] = set()
    for partition in partitions:
        number = partition.identity.season_episode_number
        if number < 1:
            hierarchy_reasons.append("Canonical číslo epizody musí být kladné.")
            continue
        seen_numbers.add(number)
        if partition.unassigned_videos and partition.confirmed_variants:
            hierarchy_reasons.append(f"E{number:02d} má kolizi s nepřiřazenou variantou.")
        lanes = [variant.videos for variant in partition.confirmed_variants]
        if partition.unassigned_videos and not partition.confirmed_variants:
            lanes.append(partition.unassigned_videos)
        for lane in lanes:
            if not conflicting_media_parts.isdisjoint(lane):
                hierarchy_reasons.append(f"E{number:02d} má duplicitu s jiným číslem části média.")
            elif incomplete_representation_segments(list(lane)):
                hierarchy_reasons.append(f"E{number:02d} má kolizi nebo neúplné části média.")
            else:
                episodes.setdefault(number, []).append(lane)

    expected, metadata_reason = _expected_count(title, provider_scope, provider_uses)
    record = title.metadata_record
    if scope_reasons:
        expected = None

    choice_by_authority = {choice.authority: choice for choice in choices}
    coverage = []
    stale = []
    manual_reason = None
    for decision in decisions:
        if authority_token is None or decision.parent_authority != authority_token:
            stale.append(decision)
        elif decision.subject_key is None:
            manual_reason = decision.reason
        else:
            choice = choice_by_authority.get(decision.subject_authority)
            if choice is not None and choice.key == decision.subject_key and expected is not None:
                coverage.append(AppliedCoverage(decision.id, choice.key, choice.label))
            else:
                stale.append(decision)

    highest = max(seen_numbers, default=0)
    standard_expected = expected - len(coverage) if expected is not None else None
    if expected is not None and highest > expected:
        hierarchy_reasons.append("Canonical čísla přesahují potvrzený rozsah metadat.")
    elif coverage and (standard_expected < 1 or highest > standard_expected):
        hierarchy_reasons.append("Potvrzené doplňkové pokrytí je v rozporu s rozsahem standardních epizod.")
    if expected is not None and record.status != "FINISHED":
        metadata_reason = "Metadata nepotvrzují dokončené vydávání epizod."

    missing_ranges = (
        _missing_ranges(standard_expected, set(episodes))
        if standard_expected is not None and not hierarchy_reasons and not metadata_reason else None
    )
    review = tuple(dict.fromkeys(hierarchy_reasons))
    if metadata_reason:
        review = (*review, metadata_reason)
    return CompletenessRow(
        title_id=title.id, collection_id=title.catalog_collection_id, name=name, scope=scope,
        part_name=part_name,
        expected=expected, available=len(episodes), missing_ranges=missing_ranges, review=review,
        collection_authority=collection_key,
        authority=episode_authority(title, expected) if missing_ranges else None,
        metadata_review=metadata_reason is not None, hierarchy_review=bool(hierarchy_reasons),
        search_values=tuple(
            value.casefold() for value in (name, scope, part_name, title.collection.local_title, title.local_title)
        ),
        episode_lanes=tuple(
            tuple(tuple(video.id for video in lane) for lane in lanes)
            for lanes in episodes.values()
        ),
        standard_expected=standard_expected,
        highest_standard=highest, authority_token=authority_token, manual_reason=manual_reason,
        coverage_choices=choices, coverage=tuple(coverage), stale_authorities=tuple(stale),
    )


def _build_inventory(
    session: Session, preference: str, *, title_id: int | None = None,
) -> tuple[CompletenessRow, ...]:
    """Evaluate D1/D2 episode facts before filtering and pagination."""
    collections = session.scalars(select(CatalogCollection).options(
        subqueryload(CatalogCollection.titles).options(
            joinedload(CatalogTitle.metadata_record).load_only(
                TitleMetadata.display_title, TitleMetadata.title_romaji,
                TitleMetadata.title_english, TitleMetadata.title_native,
                TitleMetadata.metadata_provider, TitleMetadata.metadata_external_id,
                TitleMetadata.episode_count, TitleMetadata.format, TitleMetadata.status,
                TitleMetadata.metadata_updated_at,
            ),
            joinedload(CatalogTitle.external_links.and_(active_primary_external_link_clause())),
        ),
    )).all()
    primary_titles = {
        collection.id: [
            title for title in collection.titles
            if title.effective_part_type in MAIN_CONTENT_PART_TYPES
        ]
        for collection in collections
    }

    matches = []
    provider_scopes = {}
    for collection in collections:
        titles = primary_titles[collection.id]
        name = catalog_collection_display_title(collection, preference)
        for title in titles:
            provider_scopes[title.id] = _provider_scope(title)
            if title_id is not None and title.id != title_id:
                continue
            scope = catalog_title_series_label(title)
            if scope == "—":
                scope = "Neurčená část"
            part_name = catalog_title_display_title(title, preference, videos=())
            matches.append((collection, title, name, scope, part_name))

    matches.sort(key=lambda item: (
        natural_sort_key(item[2]), item[0].id, catalog_title_sort_key(item[1]),
    ))
    if not matches:
        return ()

    collection_ids = {collection.id for collection, *_ in matches}
    in_selected_collections = CatalogTitle.catalog_collection_id.in_(collection_ids)
    selected_title_ids = select(CatalogTitle.id).where(in_selected_collections)
    # Attach manual selectors to the already loaded title objects for this page.
    session.scalars(select(CatalogTitle).where(in_selected_collections).options(
        load_only(CatalogTitle.id),
        joinedload(CatalogTitle.manual_split_rule_videos),
    )).unique().all()
    videos = session.scalars(select(Video).where(or_(
        Video.catalog_collection_id.in_(collection_ids), Video.catalog_title_id.in_(selected_title_ids),
    )).options(*_video_identity_loaders())).all()
    videos_by_title: dict[int, list[Video]] = defaultdict(list)
    videos_by_collection: dict[int, list[Video]] = defaultdict(list)
    collection_identity_reasons: dict[int, list[str]] = defaultdict(list)
    episode_candidates: set[Video] = set()
    for video in videos:
        title = video.catalog_title
        assigned_collection_id = title.catalog_collection_id if title else None
        for collection_id in {video.catalog_collection_id, assigned_collection_id} & collection_ids:
            videos_by_collection[collection_id].append(video)
        if title is not None:
            videos_by_title[title.id].append(video)
        if effective_video_numbering(video, title).is_supplementary:
            continue
        episode_candidates.add(video)
        if title is not None and video.catalog_collection_id not in {None, assigned_collection_id}:
            for collection_id in {video.catalog_collection_id, assigned_collection_id} & collection_ids:
                collection_identity_reasons[collection_id].append(
                    "Přiřazení videa ke kolekci a části je v rozporu.",
                )
        if title is None:
            collection_identity_reasons[video.catalog_collection_id].append(
                "Kolekce obsahuje video bez přiřazené části.",
            )
        elif (
            assigned_collection_id in collection_ids
            and title.effective_part_type not in MAIN_CONTENT_PART_TYPES
        ):
            collection_identity_reasons[assigned_collection_id].append(
                "Standardní epizoda je přiřazena mimo hlavní části.",
            )
        elif assigned_collection_id in collection_ids and (
            title.effective_part_type == "title"
            or (title.effective_season_number or 0) < 1
        ):
            collection_identity_reasons[assigned_collection_id].append(
                "Kolekce obsahuje možné epizody v části s neurčeným rozsahem.",
            )

    authorities = load_authorities(session)
    by_owner: dict[tuple[int, int], list[AuthorityDecision]] = defaultdict(list)
    for decision in authorities or ():
        by_owner[decision.owner].append(decision)
    scope_reasons = {}
    collection_keys = {}
    collection_choices = {}
    for collection in {collection for collection, *_ in matches}:
        collection_keys[collection.id] = collection_authority(collection)
        scope_reasons.update(_scope_reasons(
            collection, primary_titles[collection.id], videos_by_collection[collection.id],
            episode_candidates,
        ))
        collection_choices[collection.id] = (
            supplementary_choices(collection.titles, videos_by_title, preference)
            if authorities is not None else ()
        )
    provider_uses = Counter(scope for scope in provider_scopes.values() if scope is not None)
    return tuple(
        _build_row(
            title, name, scope, part_name, collection_keys[collection.id],
            videos_by_title[title.id], episode_candidates,
            scope_reasons.get(title.id, []), collection_identity_reasons[collection.id],
            provider_scopes[title.id], provider_uses,
            parent_authority(title, scope_reasons.get(title.id, []))
            if authorities is not None and title.effective_part_type != "title" else None,
            tuple(choice for choice in collection_choices[collection.id] if choice.belongs_to(title)),
            by_owner[(collection.id, title.id)],
        )
        for collection, title, name, scope, part_name in matches
    )


def _video_identity_loaders():
    return (
        joinedload(Video.catalog_title).joinedload(CatalogTitle.collection),
        joinedload(Video.catalog_collection),
        joinedload(Video.duplicate_of).joinedload(Video.catalog_title).joinedload(CatalogTitle.collection),
        joinedload(Video.video_variant_group),
    )


def install_completeness_cache(engine) -> None:
    # SQLite data_version reports commits from other connections. Invalidate
    # here as well when the connection holding this cached read commits.
    @event.listens_for(engine, "commit")
    def invalidate(connection):
        connection.info.pop(_CACHE_KEY, None)


def completeness_inventory(session: Session, preference: str) -> tuple[CompletenessRow, ...]:
    """Cache only read-model values, bounded by the connection, version and TTL."""
    connection = session.connection()
    if connection.dialect.name != "sqlite":
        return _build_inventory(session, preference)
    version = connection.exec_driver_sql("SELECT data_version FROM pragma_data_version()").scalar_one()
    cached_version, entries = connection.info.get(_CACHE_KEY, (None, {}))
    if version != cached_version:
        entries = {}
        connection.info[_CACHE_KEY] = (version, entries)
    cached = entries.get(preference)
    now = monotonic()
    if cached is not None and cached[0] > now:
        return cached[1]
    result = _build_inventory(session, preference)
    entries[preference] = (now + _CACHE_SECONDS, result)
    return result


def load_completeness_title(
    session: Session, title_id: int, preference: str,
) -> CompletenessRow | None:
    # A decision is always revalidated from its live authority, even when a
    # cached overview exists for this title.
    rows = _build_inventory(session, preference, title_id=title_id)
    return rows[0] if rows else None


def _with_subtitles(
    session: Session, rows: tuple[CompletenessRow, ...],
) -> dict[int, CompletenessRow]:
    title_ids = [row.title_id for row in rows if row.episode_lanes]
    if not title_ids:
        return {}

    by_title: dict[int, list[Video]] = defaultdict(list)
    by_id = {}
    for video in session.scalars(select(Video).where(Video.catalog_title_id.in_(title_ids)).options(
        *_video_identity_loaders(),
        selectinload(Video.audio_tracks),
        selectinload(Video.internal_subtitles),
        selectinload(Video.external_subtitle_compatibilities).joinedload(
            ExternalSubtitleCompatibility.external_subtitle,
        ).selectinload(ExternalSubtitle.compatibilities),
    )):
        by_title[video.catalog_title_id].append(video)
        by_id[video.id] = video

    enriched = {}
    for row in rows:
        if not row.episode_lanes:
            continue
        episodes = tuple(
            tuple(tuple(by_id[video_id] for video_id in lane) for lane in lanes)
            for lanes in row.episode_lanes
        )
        coverage = _subtitle_coverage(episodes, by_title[row.title_id])
        enriched[row.title_id] = replace(
            row, czsk_available=coverage["available"],
            czsk_missing=coverage["missing"], czsk_uncertain=coverage["uncertain"],
        )
    return enriched


def _section(rows: list[CompletenessRow], page: int) -> CompletenessSection:
    total = len(rows)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, page), total_pages)
    return CompletenessSection(tuple(rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]), page, total_pages, total)


def load_completeness_page(
    session: Session, *, query: str, page: int, preference: str, missing_page: int = 1,
) -> CompletenessPage:
    query = normalize_search_query(query)
    search = query.casefold()
    missing, other = [], []
    for row in completeness_inventory(session, preference):
        if not search or any(search in value for value in row.search_values):
            (missing if row.status == "incomplete" else other).append(row)

    episodes_missing = sum(row.missing_count for row in missing)
    missing_section = _section(missing, missing_page)
    other_section = _section(other, page)
    enriched = _with_subtitles(session, missing_section.rows + other_section.rows)

    def with_subtitles(section):
        return replace(section, rows=tuple(enriched.get(row.title_id, row) for row in section.rows))

    return CompletenessPage(
        with_subtitles(missing_section), with_subtitles(other_section), query, episodes_missing,
    )
