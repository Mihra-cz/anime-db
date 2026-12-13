"""Semantic identities used to validate explicit Completeness decisions."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json

from .catalog import catalog_title_display_title
from .hierarchy_types import SUPPLEMENTARY_PART_TYPES
from .metadata.link_lifecycle import confirmed_primary_external_link
from .models import CatalogTitle, Video
from .supplementary import (
    representation_conflict, supplementary_inventory, supplementary_ordinal, typed_structural_contexts,
)
from .video_paths import current_physical_filename


def _identity(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def parent_authority(title: CatalogTitle, scope_issues: list[str]) -> str:
    """Bind the scope, excluding descriptive fields and metadata refresh dates."""
    link = confirmed_primary_external_link(title)
    record = title.metadata_record
    return _identity({
        "version": 1,
        "collection": (title.collection.id, title.collection.created_at),
        "title": (title.id, title.created_at),
        "scope": (
            title.effective_part_type, title.effective_season_number, title.effective_part_number,
            title.hierarchy_manual_override, title.hierarchy_verified_at,
        ),
        "scope_issues": sorted(set(scope_issues)),
        "numbering": (
            title.numbering_mode, title.numbering_manual, title.numbering_verified_at,
            title.episode_start_offset, title.episode_start, title.episode_end,
            title.episode_filename_pattern,
            sorted(rule.video_id for rule in title.manual_split_rule_videos),
        ),
        "link": (
            title.metadata_status, link.id, link.provider, link.external_id, link.verified_at,
        ) if link else None,
        "range": (
            record.metadata_provider, record.metadata_external_id,
            record.episode_count, record.format, record.status,
        ) if link and record else None,
    })


@dataclass(frozen=True)
class CoverageChoice:
    key: str
    authority: str
    label: str
    season: int | None
    part: int | None

    def belongs_to(self, parent: CatalogTitle) -> bool:
        return (
            self.season in (None, parent.effective_season_number)
            and self.part in (None, parent.effective_part_number)
        )


@dataclass(frozen=True)
class AppliedCoverage:
    id: int
    key: str
    label: str


def supplementary_choices(
    titles: list[CatalogTitle], videos_by_title: dict[int, list[Video]], preference: str,
) -> tuple[CoverageChoice, ...]:
    """Offer known items within the collection's existing supplementary namespaces."""
    supplementary_titles = {
        title.id: title for title in titles
        if title.effective_part_type in SUPPLEMENTARY_PART_TYPES
    }
    videos = [video for title_id in supplementary_titles for video in videos_by_title[title_id]]
    if not videos:
        return ()
    contexts = typed_structural_contexts(videos, titles)
    inventory = supplementary_inventory(
        videos, collection_scope=True, titles_by_id=supplementary_titles, contexts=contexts,
    )
    invalid_titles = {video.catalog_title_id for video in inventory.invalid_duplicates}
    numbered = [(p.identity.supplementary_type, p.identity.ordinal, p.videos)
                for p in inventory.partitions if not p.requires_review]
    unnumbered = [(supplementary_ordinal(group[0], supplementary_titles[group[0].catalog_title_id]).supplementary_type,
                   None, group) for group in inventory.unnumbered_identity_groups]
    same_type_counts = Counter(
        [(p.identity.catalog_title_key, p.identity.supplementary_type) for p in inventory.partitions]
        + [(contexts[group[0]].key, kind) for kind, _, group in unnumbered]
    )
    groups = numbered + [
        (kind, ordinal, group) for kind, ordinal, group in unnumbered
        if same_type_counts[contexts[group[0]].key, kind] == 1
        and not representation_conflict(list(group))
    ]
    result = []
    for kind, ordinal, group in groups:
        title = supplementary_titles[group[0].catalog_title_id]
        if title.id in invalid_titles or any(
            video.catalog_title_id != title.id
            or video.catalog_collection_id not in {None, title.catalog_collection_id}
            or video.duplicate_of_video_id is not None
            or video.duplicate_primary_missing
            or video.video_variant_group_id is not None and (
                video.video_variant_group is None
                or video.video_variant_group.catalog_title_id != title.id
            )
            for video in group
        ):
            continue
        name = catalog_title_display_title(title, preference, videos=videos_by_title[title.id])
        key = _identity((title.id, title.created_at, kind, ordinal))
        members = sorted(group, key=lambda video: video.id)
        authority = _identity({
            "version": 1,
            "logical_item": key,
            "namespace": contexts[group[0]].key,
            "scope": (title.catalog_collection_id, title.effective_part_type,
                      title.effective_season_number, title.effective_part_number),
            "files": [
                (video.id, video.relative_path, video.size, video.mtime_ns,
                 video.media_part_number, video.video_variant_group_id)
                for video in members
            ],
        })
        result.append(CoverageChoice(
            key=key, authority=authority, label=f"{name} · {current_physical_filename(members[0])}",
            season=title.effective_season_number, part=title.effective_part_number,
        ))
    return tuple(sorted(result, key=lambda item: (item.label.casefold(), item.key)))
