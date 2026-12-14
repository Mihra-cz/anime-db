"""CSV projection of the stored catalogue and its read-only authorities."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import csv
from io import StringIO
import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload, subqueryload

from .catalog import (
    catalog_collection_display_title, catalog_title_display_title,
    effective_external_subtitle_language, effective_internal_subtitle_language,
    effective_video_content_type, language_display_label, manual_hardsub_state,
    natural_sort_key, normalize_language, reuse_episode_detections,
)
from .completeness import CompletenessRow, completeness_inventory, video_identity_loaders
from .completeness_decisions import (
    AUTHORITIES, COLLECTION_DECISIONS, DECISIONS, EPISODE_DECISIONS,
    authorities_installed, collection_authority, collection_decision_authority_matches,
    decisions_installed,
)
from .external_subtitle_compatibility import (
    VideoExternalSubtitleState, build_video_external_subtitle_states,
)
from .hierarchy_types import PART_TYPE_LABELS, VIDEO_CONTENT_TYPE_LABELS
from .media_check import build_media_check_evaluation
from .metadata.link_lifecycle import active_primary_external_link_clause
from .models import (
    CatalogCollection, CatalogTitle, ExternalSubtitle, ExternalSubtitleCompatibility,
    UnresolvedExternalSubtitle, Video,
)
from .numbering import collapses_into_duplicate_primary, effective_recap_episode_number
from .supplementary import (
    ORDINAL_TYPES, incomplete_representation_segments, supplementary_inventory, variant_group_id,
)
from .title_order import catalog_title_sort_key


EXTERNAL_EVIDENCE_COLUMNS = (
    "Externí CZ — evidence", "Externí SK — evidence", "Externí s neznámým jazykem",
)
HEADERS = (
    "Anime / kolekce", "Název části", "Typ části", "Sezóna", "Part / Cour",
    "Dostupné standardní epizody", "Očekávaný počet (metadata)",
    "Chybějící standardní epizody", "Dostupné doplňkové položky", "Typy doplňků",
    "Dostupné filmy", "Stav úplnosti", "Ruční úplnost (H2)",
    "Potvrzené doplňkové pokrytí (H2)", "Pokrytí rozsahu (H2)",
    "Práce s epizodami (D2)", "Historie D2", "Rozhodnutí kolekce", "Historie H2",
    "Externí CZ — pokrytí", "Externí SK — pokrytí",
    *EXTERNAL_EVIDENCE_COLUMNS,
    "Externí CZ/SK — ruční stav", "Interní titulky", "CZ hardsub", "SK hardsub",
)
STATUS_LABELS = {"complete": "Kompletní", "incomplete": "Nekompletní", "review": "K ověření"}
LANGUAGES = ("cs", "sk")
UNSAFE_CELL = re.compile(r"^[\t\r\n]|^[\s\ufeff]*[=+\-@＝＋－＠]")
Lanes = tuple[tuple[Video, ...], ...]


def _cell(value: str | int | None) -> str | int:
    if isinstance(value, str) and UNSAFE_CELL.match(value):
        return "'" + value
    return "" if value is None else value


def _join(values) -> str:
    return " | ".join(values)


def _counts(values) -> str:
    return _join(f"{label} {count}" for label, count in values if count)


def _load_catalog(session: Session):
    links = joinedload(CatalogTitle.external_links.and_(active_primary_external_link_clause()))
    collections = session.scalars(select(CatalogCollection).options(
        subqueryload(CatalogCollection.titles).options(joinedload(CatalogTitle.metadata_record), links),
    )).all()
    detached_titles = session.scalars(select(CatalogTitle).where(
        CatalogTitle.catalog_collection_id.is_(None)
    ).options(joinedload(CatalogTitle.metadata_record))).all()
    videos = session.scalars(select(Video).order_by(Video.id).options(
        *video_identity_loaders(),
        selectinload(Video.audio_tracks), selectinload(Video.internal_subtitles),
        selectinload(Video.external_subtitle_compatibilities).joinedload(
            ExternalSubtitleCompatibility.external_subtitle,
        ).selectinload(ExternalSubtitle.compatibilities),
    )).all()
    return collections, detached_titles, videos


def _owner_matches(snapshot, collection, title, *, h2=False) -> bool:
    """Check durable owner identity before attaching an obsolete decision to a row."""
    try:
        stored = json.loads(snapshot)
        collection_stamp = collection.created_at
        if h2:
            return (
                stored["collection"] == [collection.id, str(collection_stamp)]
                and stored["title"] == [title.id, str(title.created_at)]
            )
        return stored["collection_created_at"] == collection_stamp.isoformat() and (
            title is None or stored["title_created_at"] == title.created_at.isoformat()
        )
    except (ValueError, KeyError, TypeError):
        return False


def _decisions(session: Session, collections, rows, titles):
    active, historical = defaultdict(set), defaultdict(set)
    collection_states = {}
    if decisions_installed(session):
        authorities = {key: collection_authority(collection) for key, collection in collections.items()}
        for entry in session.execute(select(DECISIONS)).mappings():
            collection_id, title_id, number = (
                entry["collection_id"], entry["title_id"], entry["episode_number"],
            )
            collection = collections.get(collection_id)
            title = titles.get(title_id)
            snapshot = entry["authority"]
            if collection is None:
                continue
            if title_id == 0:
                if collection_decision_authority_matches(snapshot, authorities[collection_id]):
                    collection_states[collection_id] = COLLECTION_DECISIONS[entry["state"]]
                elif _owner_matches(snapshot, collection, None):
                    historical[(collection_id, 0)].add((0, COLLECTION_DECISIONS[entry["state"]]))
            elif title is not None and title.catalog_collection_id == collection_id:
                label = (number, EPISODE_DECISIONS[entry["state"]])
                row = rows.get(title_id)
                if (
                    row and row.authority and row.authority == snapshot
                    and any(number in gap for gap in row.missing_ranges or ())
                ):
                    active[(collection_id, title_id)].add(label)
                elif _owner_matches(snapshot, collection, title):
                    historical[(collection_id, title_id)].add(label)
    obsolete_h2 = defaultdict(Counter)
    if authorities_installed(session):
        for entry in session.execute(select(
            AUTHORITIES.c.id, AUTHORITIES.c.collection_id, AUTHORITIES.c.title_id,
            AUTHORITIES.c.parent_authority, AUTHORITIES.c.subject_key, AUTHORITIES.c.active,
        )).mappings():
            collection_id, title_id = entry["collection_id"], entry["title_id"]
            collection, title = collections.get(collection_id), titles.get(title_id)
            if collection is None or title is None or title.catalog_collection_id != collection_id:
                continue
            manual = entry["subject_key"] is None
            row = rows.get(title_id)
            if entry["active"] and row and (
                (manual and row.manual_reason and entry["parent_authority"] == row.authority_token)
                or any(coverage.id == entry["id"] for coverage in row.coverage)
            ):
                continue
            if _owner_matches(entry["parent_authority"], collection, title, h2=True):
                obsolete_h2[title_id]["Ruční úplnost" if manual else "Doplňkové pokrytí"] += 1
    return active, historical, collection_states, obsolete_h2


def _complete_lanes(videos: tuple[Video, ...]) -> Lanes:
    by_variant = defaultdict(list)
    for video in videos:
        by_variant[variant_group_id(video)].append(video)
    return tuple(
        tuple(lane) for group, lane in by_variant.items()
        if (group is not None or len(by_variant) == 1) and not incomplete_representation_segments(lane)
    )


def _supplementary_items(videos: list[Video], titles: dict[int, CatalogTitle]):
    """Use the shared typed namespaces without guessing ownership across titles."""
    inventory = supplementary_inventory(videos, titles_by_id=titles, collection_scope=True)
    uncertain = defaultdict(set)
    for video in inventory.invalid_duplicates:
        uncertain[video.catalog_title_id].add(effective_video_content_type(video))

    numbered = [(p.identity.supplementary_type, p.videos) for p in inventory.partitions]
    unnumbered = [(effective_video_content_type(group[0]), group)
                  for group in inventory.unnumbered_identity_groups]
    variant_groups_without_ordinal = Counter(
        (group[0].catalog_title_id, kind) for kind, group in unnumbered
        if any(variant_group_id(video) is not None for video in group)
    )
    recaps = defaultdict(list)
    for video in videos:
        if effective_video_content_type(video) == "recap":
            position = effective_recap_episode_number(video)
            if position is not None:
                recaps[video.catalog_title_id, position].append(video)
    numbered.extend(("recap", tuple(group)) for group in recaps.values())
    for kind, group in unnumbered:
        title_id = group[0].catalog_title_id
        has_variant = any(variant_group_id(video) is not None for video in group)
        if has_variant and variant_groups_without_ordinal[title_id, kind] > 1:
            uncertain[title_id].add(kind)
        else:
            numbered.append((kind, group))

    items = defaultdict(lambda: defaultdict(list))
    for kind, group in numbered:
        owners = {video.catalog_title_id for video in group}
        lanes = _complete_lanes(group)
        if len(owners) == 1 and lanes:
            items[group[0].catalog_title_id][kind].append(lanes)
        else:
            for title_id in owners:
                uncertain[title_id].add(kind)
    return items, uncertain


@dataclass(frozen=True)
class SubtitleEvidence:
    confirmed: frozenset[str]
    automatic: frozenset[str]
    candidate: frozenset[str]
    incompatible: frozenset[str]
    seeking: bool
    unavailable: bool

    @property
    def available(self) -> frozenset[str]:
        return self.confirmed | self.automatic


def _subtitle_evidence(video: Video, state: VideoExternalSubtitleState, by_id) -> SubtitleEvidence:
    evaluation = build_media_check_evaluation(video, external_subtitle_state=state, known_videos=by_id)
    automatic = set(state.automatic_subtitles)
    return SubtitleEvidence(
        confirmed=frozenset(effective_external_subtitle_language(asset)
                            for asset in state.compatible_subtitles if asset not in automatic),
        automatic=frozenset(map(effective_external_subtitle_language, state.automatic_subtitles)),
        candidate=frozenset(map(effective_external_subtitle_language, state.unknown_candidate_subtitles)),
        incompatible=frozenset(map(effective_external_subtitle_language, state.incompatible_subtitles)),
        seeking=evaluation.manual_seeking_recorded,
        unavailable=evaluation.manual_unavailable_recorded,
    )


def _external_columns(
    items: list[Lanes], videos: list[Video], evidence: dict[Video, SubtitleEvidence],
) -> tuple[str, ...]:
    per_item = [[[evidence[video] for video in lane] for lane in item] for item in items]
    counted = {video for item in items for lane in item for video in lane}
    other = [evidence[video] for video in videos if video not in counted]
    coverage, detail = [], []
    for language in LANGUAGES:
        counts = Counter()
        for lanes in per_item:
            confirmed = any(all(language in video.confirmed for video in lane) for lane in lanes)
            available = any(all(language in video.available for video in lane) for lane in lanes)
            flat = [video for lane in lanes for video in lane]
            counts["confirmed"] += confirmed
            counts["automatic"] += available and not confirmed
            counts["partial"] += not available and any(language in video.available for video in flat)
            counts["candidate"] += any(language in video.candidate for video in flat)
            counts["incompatible"] += any(language in video.incompatible for video in flat)
        available = counts["confirmed"] + counts["automatic"]
        coverage.append(
            f'Mám {available} z {len(items)} | Potvrzeno {counts["confirmed"]} | S automatikou {counts["automatic"]}'
            if items else ""
        )
        labels = _counts((
            ("Částečné", counts["partial"]), ("Kandidát", counts["candidate"]),
            ("Nekompatibilní pár", counts["incompatible"]),
        ))
        outside = _join(label for label, attribute in (
            ("potvrzený pár", "confirmed"), ("automatický pár", "automatic"),
            ("kandidát", "candidate"), ("nekompatibilní pár", "incompatible"),
        ) if any(language in getattr(video, attribute) for video in other))
        detail.append(_join(filter(None, (labels, f"Mimo vyhodnocené položky ({outside})" if outside else ""))))

    per_item_evidence = [[video for lane in lanes for video in lane] for lanes in per_item]
    unknown = _counts((
        ("Kompatibilní", sum(any("unknown" in video.available for video in item) for item in per_item_evidence)),
        ("Kandidát", sum(any("unknown" in video.candidate for video in item) for item in per_item_evidence)),
    ))
    workflow = _join(filter(None, (
        _counts((
            ("Sháním", sum(any(video.seeking for video in item) for item in per_item_evidence)),
            ("Neexistují", sum(any(video.unavailable for video in item) for item in per_item_evidence)),
        )),
        "Sháním mimo vyhodnocené položky" if any(video.seeking for video in other) else "",
        "Neexistují mimo vyhodnocené položky" if any(video.unavailable for video in other) else "",
    )))
    return (*coverage, *detail, unknown, workflow)


def _hardsub(videos: list[Video], field: str) -> str:
    states = {
        "Neurčeno" if manual_hardsub_state(video) == "unknown"
        else "Ano" if getattr(video, field) else "Ne"
        for video in videos
    }
    return _join(state for state in ("Ano", "Ne", "Neurčeno") if state in states)


def _unassigned_subtitles(session: Session) -> dict[str, str]:
    counts = Counter(
        (normalize_language(language), status)
        for language, status in session.execute(select(
            UnresolvedExternalSubtitle.normalized_language, UnresolvedExternalSubtitle.status,
        ))
    )
    if not any(language in (*LANGUAGES, "unknown") for language, _ in counts):
        return {}
    result = {"Název části": "Nepřiřazené externí titulky", "Typ části": "Titulky"}
    for language, column in zip((*LANGUAGES, "unknown"), EXTERNAL_EVIDENCE_COLUMNS):
        result[column] = _counts((
            ("Potvrzeno bez odpovídajícího videa", counts[language, "confirmed_no_match"]),
            ("Čeká na rozhodnutí", counts[language, "unresolved"]),
        ))
    return result


def _decision_text(values) -> str:
    return _join(f"E{number:02d} {label}" if number else label for number, label in sorted(values))


def _catalog_rows(session: Session, preference: str):
    rows = {row.title_id: row for row in completeness_inventory(session, preference)}
    collections, detached_titles, videos = _load_catalog(session)
    titles = {title.id: title for collection in collections for title in collection.titles}
    titles.update((title.id, title) for title in detached_titles)
    collection_by_id = {collection.id: collection for collection in collections}
    active, historical, collection_states, obsolete_h2 = _decisions(session, collection_by_id, rows, titles)

    by_id = {video.id: video for video in videos}
    states = build_video_external_subtitle_states(videos)
    evidence = {video: _subtitle_evidence(video, states[video.id], by_id) for video in videos}
    videos_by_title, unassigned = defaultdict(list), defaultdict(list)
    for video in videos:
        if collapses_into_duplicate_primary(video, known_videos=by_id):
            continue
        if video.catalog_title_id in titles:
            videos_by_title[video.catalog_title_id].append(video)
        else:
            unassigned[video.catalog_collection_id].append(video)

    supplementary, uncertain_supplementary = _supplementary_items(
        [video for group in videos_by_title.values() for video in group], titles,
    )
    parts = []
    for collection in collections:
        name = catalog_collection_display_title(collection, preference)
        parts.extend((name, collection.id, title, videos_by_title[title.id]) for title in collection.titles)
        remaining = unassigned.pop(collection.id, [])
        if remaining or not collection.titles:
            parts.append((name, collection.id, None, remaining))
    for title in detached_titles:
        parts.append(("Bez kolekce", None, title, videos_by_title[title.id]))
    if unassigned:
        parts.append(("Bez kolekce", None, None, [video for group in unassigned.values() for video in group]))
    parts.sort(key=lambda part: (
        natural_sort_key(part[0]), part[1] or 0, part[2] is None,
        catalog_title_sort_key(part[2]) if part[2] is not None else (),
    ))

    for name, collection_id, title, part_videos in parts:
        title_id = title.id if title is not None else 0
        kind = title.effective_part_type if title is not None else "title"
        row: CompletenessRow | None = rows.get(title_id)
        standard_items = [
            tuple(tuple(by_id[video_id] for video_id in lane) for lane in episode)
            for episode in row.episode_lanes
        ] if row is not None else []
        extra_items = supplementary[title_id]
        uncertain = uncertain_supplementary[title_id] if title is not None else {
            effective_video_content_type(video) for video in part_videos
        } & ORDINAL_TYPES
        films = extra_items.get("film", [])
        extras = [item for kind, group in extra_items.items() if kind != "film" for item in group]
        types = _join(
            f"{VIDEO_CONTENT_TYPE_LABELS[type_key]} {len(extra_items.get(type_key, ()))}"
            + (" (další neurčeno)" if type_key in uncertain else "")
            for type_key in sorted((set(extra_items) | uncertain) - {"film"})
        )
        status = (
            "Kompletní (ručně)" if row.manual_reason else STATUS_LABELS[row.status]
        ) if row is not None else (
            "K ověření" if kind in {"season", "part", "cour", "title", "migration_review"}
            else "Nehodnotí se"
        )
        languages = {
            effective_internal_subtitle_language(track)
            for video in part_videos for track in video.internal_subtitles
        }
        owner = collection_id, title_id
        d2_history = historical[owner] | historical[collection_id, 0]
        yield (
            name, catalog_title_display_title(title, preference, videos=()) if title is not None
            else ("Videa bez logické části" if part_videos else "Kolekce bez částí"),
            PART_TYPE_LABELS.get(kind, "Kontrola migrace" if kind == "migration_review" else "Neurčeno"),
            title.effective_season_number if title is not None else None,
            title.effective_part_number if title is not None else None,
            row.available if row is not None else None,
            row.expected if row is not None else None,
            row.missing_count if row is not None and row.missing_ranges is not None else None,
            len(extras), types, len(films) if "film" not in uncertain else None, status,
            "Potvrzeno" if row is not None and row.manual_reason else "",
            len(row.coverage) if row is not None and row.coverage else None,
            f"{row.metadata_covered} z {row.expected}" if row is not None and row.coverage else "",
            _decision_text(active[owner]), _decision_text(d2_history), collection_states.get(collection_id),
            _counts((f"{label} neplatná" if label == "Ruční úplnost" else f"{label} neplatné", count)
                    for label, count in sorted(obsolete_h2[title_id].items())),
            *_external_columns(standard_items + films + extras, part_videos, evidence),
            _join("Neznámý jazyk" if lang == "unknown" else language_display_label(lang)
                  for lang in sorted(languages)),
            _hardsub(part_videos, "manual_hardsub_cs"), _hardsub(part_videos, "manual_hardsub_sk"),
        )


def export_catalog_csv(session: Session, preference: str) -> bytes:
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(HEADERS)
    with session.no_autoflush, reuse_episode_detections():
        writer.writerows(map(_cell, row) for row in _catalog_rows(session, preference))
        unassigned = _unassigned_subtitles(session)
    if unassigned:
        writer.writerow(unassigned.get(header, "") for header in HEADERS)
    return output.getvalue().encode("utf-8-sig")
