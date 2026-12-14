"""One read-only CSV row per anime in the stored catalogue."""
from __future__ import annotations

from collections import defaultdict
import csv
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
import re

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload, subqueryload

from .catalog import (
    catalog_collection_display_title, catalog_title_display_title, effective_video_content_type,
    natural_sort_key, reuse_episode_detections,
)
from .completeness import completeness_inventory, video_identity_loaders
from .hierarchy_types import MAIN_CONTENT_PART_TYPES
from .media_check import CZSK_SUBTITLE_LANGUAGES, build_media_check_evaluation
from .models import CatalogCollection, CatalogTitle, ExternalSubtitleCompatibility, Video
from .numbering import effective_video_numbering, is_confirmed_duplicate, logical_episode_partitions
from .supplementary import incomplete_representation_segments, supplementary_inventory, variant_group_id


HEADERS = (
    "Anime", "Sezóny", "Části / Cour", "Epizody", "Filmy", "Doplňky",
    "CZ/SK titulky (%)", "CZ/SK hardsub (%)", "CZ/SK celkem (%)",
)
UNSAFE_CELL = re.compile(r"^[\t\r\n]|^[\s\ufeff]*[=+\-@＝＋－＠]")
PART_TYPES = frozenset({"part", "cour"})
SUPPLEMENTARY_TYPES = frozenset({"ova", "special", "bonus"})
Lanes = tuple[tuple[Video, ...], ...]


def _load_catalog(session: Session):
    collections = session.scalars(select(CatalogCollection).order_by(CatalogCollection.id).options(
        subqueryload(CatalogCollection.titles).joinedload(CatalogTitle.metadata_record),
    )).all()
    standalone = session.scalars(select(CatalogTitle).where(
        CatalogTitle.catalog_collection_id.is_(None)
    ).order_by(CatalogTitle.id).options(joinedload(CatalogTitle.metadata_record))).all()
    videos = session.scalars(select(Video).where(Video.catalog_title_id.is_not(None)).options(
        *video_identity_loaders(),
        selectinload(Video.audio_tracks),
        selectinload(Video.internal_subtitles),
        selectinload(Video.external_subtitle_compatibilities).joinedload(
            ExternalSubtitleCompatibility.external_subtitle,
        ),
    )).all()
    return collections, standalone, videos


def _complete_lanes(videos: tuple[Video, ...]) -> Lanes:
    by_variant = defaultdict(list)
    for video in videos:
        # Valid secondaries were folded by the inventory. Any remaining secondary
        # or broken variant cannot establish a representation on its own.
        if is_confirmed_duplicate(video) or video.duplicate_primary_missing:
            continue
        variant = video.video_variant_group
        if video.video_variant_group_id is not None and (
            variant is None or variant.catalog_title_id != video.catalog_title_id
        ):
            continue
        by_variant[variant_group_id(video)].append(video)
    return tuple(
        tuple(lane) for group, lane in by_variant.items()
        if (group is not None or len(by_variant) == 1) and not incomplete_representation_segments(lane)
    )


def _supplementary_items(videos: list[Video], titles: dict[int, CatalogTitle]):
    inventory = supplementary_inventory(videos, titles_by_id=titles, collection_scope=True)
    by_title = defaultdict(lambda: defaultdict(list))
    undetermined = defaultdict(set)
    numbered_types = set()
    for partition in inventory.partitions:
        kind = partition.identity.supplementary_type
        if kind != "film" and kind not in SUPPLEMENTARY_TYPES:
            continue
        title_ids = {video.catalog_title_id for video in partition.videos}
        numbered_types.update((title_id, kind) for title_id in title_ids)
        if partition.requires_review and len(title_ids) > 1:
            for title_id in title_ids:
                undetermined[title_id].add(kind)
        elif lanes := _complete_lanes(partition.videos):
            # A resolved namespace may span containers. All members contribute
            # to the same collection row, so emit the logical item once.
            by_title[partition.videos[0].catalog_title_id][kind].append(lanes)
        else:
            undetermined[partition.videos[0].catalog_title_id].add(kind)
    unnumbered = defaultdict(list)
    for group in inventory.unnumbered_identity_groups:
        kind = effective_video_content_type(group[0])
        if kind == "film" or kind in SUPPLEMENTARY_TYPES:
            unnumbered[group[0].catalog_title_id, kind].append(group)
    for (title_id, kind), groups in unnumbered.items():
        # A single group can be a whole item or complete Media Parts. Multiple
        # groups need explicit identities, including alongside numbered items.
        if (
            len(groups) == 1
            and (title_id, kind) not in numbered_types
            and (lanes := _complete_lanes(groups[0]))
        ):
            by_title[title_id][kind].append(lanes)
        else:
            undetermined[title_id].add(kind)
    return by_title, undetermined


def _episodes_without_completeness(title: CatalogTitle, videos: list[Video]) -> list[Lanes]:
    partitions = logical_episode_partitions([
        video for video in videos if effective_video_numbering(video, title).is_standard
    ], catalog_title=title)
    return [
        lanes for partition in partitions
        if partition.identity.season_episode_number > 0 and (lanes := _complete_lanes(partition.videos))
    ]


def _coverage(items: list[Lanes], videos_by_id: dict[int, Video]) -> tuple[str, str, str]:
    denominator = subtitles = hardsub = combined = 0
    for item in items:
        eligible = covered_by_subtitles = covered_by_hardsub = False
        for lane in item:
            checks = [build_media_check_evaluation(video, known_videos=videos_by_id) for video in lane]
            profiles = [check.factual for check in checks if check.subtitle_required and check.completion_required]
            if not profiles:
                continue
            eligible = True
            covered_by_subtitles |= all(
                not CZSK_SUBTITLE_LANGUAGES.isdisjoint(
                    profile.internal_subtitle_languages | profile.external_subtitle_languages
                ) for profile in profiles
            )
            covered_by_hardsub |= all(
                not CZSK_SUBTITLE_LANGUAGES.isdisjoint(profile.hardsub_languages) for profile in profiles
            )
        denominator += eligible
        subtitles += covered_by_subtitles
        hardsub += covered_by_hardsub
        combined += covered_by_subtitles or covered_by_hardsub
    if not denominator:
        return "", "", ""

    def percent(count: int) -> str:
        value = (Decimal(100 * count) / denominator).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        return format(value, "f").replace(".", ",")

    return percent(subtitles), percent(hardsub), percent(combined)


def _catalog_rows(session: Session, preference: str):
    completeness = {row.title_id: row for row in completeness_inventory(session, preference)}
    collections, standalone, videos = _load_catalog(session)
    titles = {title.id: title for group in collections for title in group.titles}
    titles.update((title.id, title) for title in standalone)
    videos_by_id = {video.id: video for video in videos}
    videos_by_title = defaultdict(list)
    for video in videos:
        videos_by_title[video.catalog_title_id].append(video)
    supplementary, undetermined = _supplementary_items(videos, titles)

    groups = [
        (catalog_collection_display_title(collection, preference), collection.titles)
        for collection in collections
    ] + [
        (catalog_title_display_title(title, preference, videos=()), [title]) for title in standalone
    ]
    for name, members in sorted(groups, key=lambda group: natural_sort_key(group[0])):
        season_numbers = set()
        unnumbered_seasons = []
        part_count = 0
        episodes, films, extras = [], [], []
        undetermined_types = set()
        for title in members:
            part_type = title.effective_part_type
            if part_type in MAIN_CONTENT_PART_TYPES:
                if (season_number := title.effective_season_number) is not None and season_number > 0:
                    season_numbers.add(season_number)
                else:
                    unnumbered_seasons.append(part_type)
            part_count += part_type in PART_TYPES or (
                part_type == "season" and title.effective_part_number is not None
            )

            if (row := completeness.get(title.id)) is not None:
                episodes.extend(
                    tuple(tuple(videos_by_id[video_id] for video_id in lane) for lane in episode)
                    for episode in row.episode_lanes
                )
            else:
                episodes.extend(_episodes_without_completeness(title, videos_by_title[title.id]))
            for kind, items in supplementary[title.id].items():
                (films if kind == "film" else extras).extend(items)
            undetermined_types.update(undetermined[title.id])

        season_count: int | None = len(season_numbers)
        if unnumbered_seasons:
            season_count = 1 if unnumbered_seasons == ["season"] and not season_numbers else None
        film_count = None if "film" in undetermined_types else len(films)
        extra_count = None if SUPPLEMENTARY_TYPES & undetermined_types else len(extras)
        coverage = ("", "", "") if undetermined_types else _coverage(episodes + films + extras, videos_by_id)
        safe_name = "'" + name if UNSAFE_CELL.match(name) else name
        yield (
            safe_name, season_count, part_count, len(episodes), film_count, extra_count, *coverage,
        )


def export_catalog_csv(session: Session, preference: str) -> bytes:
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(HEADERS)
    with session.no_autoflush, reuse_episode_detections():
        writer.writerows(_catalog_rows(session, preference))
    return output.getvalue().encode("utf-8-sig")
