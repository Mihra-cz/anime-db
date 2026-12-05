from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .hierarchy_authority import manual_hierarchy_snapshot_is_complete
from .physical_naming_types import MAX_PHYSICAL_TEXT_LENGTH, PHYSICAL_NAMING_CHOICE_KINDS
from .physical_layout_types import PHYSICAL_LAYOUT_KINDS


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    relative_path: Mapped[str] = mapped_column(String, unique=True, index=True)
    root_folder: Mapped[str] = mapped_column(String, index=True)
    filename: Mapped[str] = mapped_column(String)
    size: Mapped[int] = mapped_column(Integer)
    mtime_ns: Mapped[int] = mapped_column(Integer)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    video_codec: Mapped[str | None] = mapped_column(String, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_type: Mapped[str] = mapped_column(String, default="other", server_default="other", index=True)
    manual_hardsub_cs: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    manual_hardsub_sk: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    manual_hardsub_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    czsk_availability_manual: Mapped[str | None] = mapped_column(String, nullable=True)
    local_episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    season_episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    absolute_episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    external_episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_number_source: Mapped[str] = mapped_column(String, default="unknown", server_default="unknown")
    episode_number_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    episode_number_manual_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Recap positions use exact integer tenths (14.5 -> 145).  Keeping this
    # authority separate preserves the integer-only canonical episode axis and
    # avoids SQLite/float rounding in every DB/backend/form round-trip.
    recap_episode_number_manual_tenths: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    episode_number_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_type_manual: Mapped[str | None] = mapped_column(String, nullable=True)
    media_part_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duplicate_status_manual: Mapped[str | None] = mapped_column(
        String, nullable=True, index=True
    )
    duplicate_confirmation_kind: Mapped[str | None] = mapped_column(String, nullable=True)
    duplicate_of_video_id: Mapped[int | None] = mapped_column(
        ForeignKey("videos.id", ondelete="SET NULL"), nullable=True, index=True
    )
    duplicate_primary_missing: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    catalog_title_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_titles.id"), nullable=True, index=True
    )
    video_variant_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_variant_groups.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    catalog_collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_collections.id"), nullable=True, index=True
    )

    audio_tracks: Mapped[list[AudioTrack]] = relationship(cascade="all, delete-orphan")
    internal_subtitles: Mapped[list[InternalSubtitle]] = relationship(cascade="all, delete-orphan")
    external_subtitle_compatibilities: Mapped[
        list[ExternalSubtitleCompatibility]
    ] = relationship(back_populates="video", cascade="all, delete-orphan")
    duplicate_of: Mapped[Video | None] = relationship(
        "Video", remote_side=[id], foreign_keys=[duplicate_of_video_id],
        back_populates="duplicate_copies", post_update=True,
    )
    duplicate_copies: Mapped[list[Video]] = relationship(
        "Video", foreign_keys=[duplicate_of_video_id], back_populates="duplicate_of",
    )
    catalog_title: Mapped[CatalogTitle | None] = relationship(back_populates="videos")
    video_variant_group: Mapped[VideoVariantGroup | None] = relationship(
        back_populates="videos"
    )
    catalog_collection: Mapped[CatalogCollection | None] = relationship(back_populates="videos")
    manual_split_rule_videos: Mapped[list[ManualSplitRuleVideo]] = relationship(
        back_populates="video", cascade="all, delete-orphan",
    )


METADATA_STATUSES = (
    "unlinked", "candidates_available", "linked_auto", "linked_manual",
    "conflict", "migration_review_required", "unavailable", "error",
)
HIERARCHY_STATUSES = (
    "automatic", "review_required", "verified", "conflict", "not_applicable",
)


class CatalogCollection(Base):
    __tablename__ = "catalog_collections"
    id: Mapped[int] = mapped_column(primary_key=True)
    local_title: Mapped[str] = mapped_column(String, nullable=False)
    normalized_local_title: Mapped[str] = mapped_column(String, nullable=False, index=True)
    relative_root_path: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    manual_display_title: Mapped[str | None] = mapped_column(String, nullable=True)
    hierarchy_status: Mapped[str] = mapped_column(
        String, default="automatic", server_default="automatic", index=True
    )
    hierarchy_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hierarchy_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    local_period_hint: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    titles: Mapped[list[CatalogTitle]] = relationship(back_populates="collection")
    videos: Mapped[list[Video]] = relationship(back_populates="catalog_collection")
    physical_naming_choice: Mapped[PhysicalNamingChoice | None] = relationship(
        foreign_keys="PhysicalNamingChoice.catalog_collection_id",
        cascade="all, delete-orphan", passive_deletes=True,
    )
    __table_args__ = (CheckConstraint(
        "hierarchy_status IN ('automatic','review_required','verified','conflict','not_applicable')",
        name="ck_catalog_collection_hierarchy_status",
    ),)


class CatalogTitle(Base):
    __tablename__ = "catalog_titles"
    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_collections.id"), nullable=True, index=True
    )
    local_title: Mapped[str] = mapped_column(String, nullable=False)
    normalized_local_title: Mapped[str] = mapped_column(String, nullable=False, index=True)
    relative_root_path: Mapped[str] = mapped_column(String, nullable=False, index=True)
    part_type: Mapped[str] = mapped_column(String, default="title", server_default="title")
    season_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    season_label: Mapped[str | None] = mapped_column(String, nullable=True)
    original_folder_name: Mapped[str | None] = mapped_column(String, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    part_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_start_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    numbering_mode: Mapped[str] = mapped_column(String, default="unknown", server_default="unknown")
    numbering_manual: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    numbering_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hierarchy_manual_override: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    season_number_manual: Mapped[int | None] = mapped_column(Integer, nullable=True)
    part_number_manual: Mapped[int | None] = mapped_column(Integer, nullable=True)
    season_label_manual: Mapped[str | None] = mapped_column(String, nullable=True)
    part_type_manual: Mapped[str | None] = mapped_column(String, nullable=True)
    sort_order_manual: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hierarchy_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    episode_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_filename_pattern: Mapped[str | None] = mapped_column(String, nullable=True)
    manual_display_title: Mapped[str | None] = mapped_column(String, nullable=True)
    preferred_metadata_provider: Mapped[str | None] = mapped_column(String, nullable=True)
    preferred_external_id: Mapped[str | None] = mapped_column(String, nullable=True)
    metadata_status: Mapped[str] = mapped_column(String, default="unlinked", server_default="unlinked")
    metadata_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    metadata_requirement_manual: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    videos: Mapped[list[Video]] = relationship(back_populates="catalog_title")
    video_variant_groups: Mapped[list[VideoVariantGroup]] = relationship(
        back_populates="catalog_title",
        cascade="all, delete-orphan",
    )
    collection: Mapped[CatalogCollection | None] = relationship(back_populates="titles")
    manual_split_rule_videos: Mapped[list[ManualSplitRuleVideo]] = relationship(
        back_populates="catalog_title", cascade="all, delete-orphan",
    )
    external_links: Mapped[list[ExternalTitleLink]] = relationship(cascade="all, delete-orphan")
    metadata_record: Mapped[TitleMetadata | None] = relationship(cascade="all, delete-orphan")
    metadata_candidates: Mapped[list[MetadataCandidate]] = relationship(cascade="all, delete-orphan")
    artwork: Mapped[list[Artwork]] = relationship(cascade="all, delete-orphan")
    physical_naming_choice: Mapped[PhysicalNamingChoice | None] = relationship(
        foreign_keys="PhysicalNamingChoice.catalog_title_id",
        cascade="all, delete-orphan", passive_deletes=True,
    )
    physical_layout_choice: Mapped[PhysicalLayoutChoice | None] = relationship(
        cascade="all, delete-orphan", passive_deletes=True,
    )
    __table_args__ = (CheckConstraint(
        "metadata_status IN ('unlinked','candidates_available','linked_auto','linked_manual','conflict','migration_review_required','unavailable','error')",
        name="ck_catalog_title_metadata_status",
    ),)

    @property
    def effective_season_number(self) -> int | None:
        if manual_hierarchy_snapshot_is_complete(self):
            return self.season_number_manual
        return self.season_number

    @property
    def effective_season_label(self) -> str | None:
        if manual_hierarchy_snapshot_is_complete(self):
            return self.season_label_manual
        return self.season_label

    @property
    def effective_part_number(self) -> int | None:
        if manual_hierarchy_snapshot_is_complete(self):
            return self.part_number_manual
        return self.part_number if self.part_type in {"part", "cour"} else None

    @property
    def effective_part_type(self) -> str:
        if manual_hierarchy_snapshot_is_complete(self):
            return self.part_type_manual
        return self.part_type

    @property
    def effective_sort_order(self) -> int:
        if (
            manual_hierarchy_snapshot_is_complete(self)
            and self.sort_order_manual is not None
        ):
            return self.sort_order_manual
        return self.sort_order


class PhysicalNamingChoice(Base):
    """One explicit human text snapshot, never hierarchy or metadata authority."""

    __tablename__ = "physical_naming_choices"

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_collections.id", ondelete="CASCADE"), nullable=True,
        unique=True, index=True,
    )
    catalog_title_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_titles.id", ondelete="CASCADE"), nullable=True,
        unique=True, index=True,
    )
    physical_text: Mapped[str] = mapped_column(Text, nullable=False)
    choice_kind: Mapped[str] = mapped_column(String, nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    basis_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "(catalog_collection_id IS NOT NULL AND catalog_title_id IS NULL) OR "
            "(catalog_collection_id IS NULL AND catalog_title_id IS NOT NULL)",
            name="ck_physical_naming_choice_owner",
        ),
        CheckConstraint(
            f"length(trim(physical_text)) BETWEEN 1 AND {MAX_PHYSICAL_TEXT_LENGTH} "
            "AND instr(physical_text, char(0)) = 0",
            name="ck_physical_naming_choice_text",
        ),
        CheckConstraint(
            "choice_kind IN (" + ",".join(repr(kind) for kind in PHYSICAL_NAMING_CHOICE_KINDS) + ")",
            name="ck_physical_naming_choice_kind",
        ),
        CheckConstraint("json_valid(basis_snapshot_json)", name="ck_physical_naming_choice_basis_json"),
    )


class PhysicalLayoutChoice(Base):
    """An explicit human grouping decision owned only by one CatalogTitle."""

    __tablename__ = "physical_layout_choices"

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_title_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_titles.id", ondelete="CASCADE"), nullable=False,
        unique=True, index=True,
    )
    layout_kind: Mapped[str] = mapped_column(String, nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    basis_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "layout_kind IN (" + ",".join(repr(kind) for kind in PHYSICAL_LAYOUT_KINDS) + ")",
            name="ck_physical_layout_choice_kind",
        ),
        CheckConstraint("json_valid(basis_snapshot_json)", name="ck_physical_layout_choice_basis_json"),
    )


class VideoVariantGroup(Base):
    """Manual-authority release/content lane scoped to one CatalogTitle."""

    __tablename__ = "video_variant_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_title_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_titles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    manual_label: Mapped[str] = mapped_column(String, nullable=False)
    release_source: Mapped[str | None] = mapped_column(String, nullable=True)
    content_variant: Mapped[str | None] = mapped_column(String, nullable=True)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    catalog_title: Mapped[CatalogTitle] = relationship(
        back_populates="video_variant_groups"
    )
    videos: Mapped[list[Video]] = relationship(back_populates="video_variant_group")

    __table_args__ = (
        CheckConstraint(
            "length(trim(manual_label)) > 0",
            name="ck_video_variant_group_manual_label",
        ),
        CheckConstraint(
            "release_source IS NULL OR release_source IN "
            "('tv','bd','web','dvd','other')",
            name="ck_video_variant_group_release_source",
        ),
        CheckConstraint(
            "content_variant IS NULL OR content_variant IN "
            "('censored','uncensored','other')",
            name="ck_video_variant_group_content_variant",
        ),
    )


class ManualSplitRuleVideo(Base):
    """Explicit manual-split membership, independent of resulting assignment."""

    __tablename__ = "manual_split_rule_videos"

    catalog_title_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_titles.id", ondelete="CASCADE"), primary_key=True,
    )
    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True,
    )
    catalog_title: Mapped[CatalogTitle] = relationship(
        back_populates="manual_split_rule_videos",
    )
    video: Mapped[Video] = relationship(back_populates="manual_split_rule_videos")

    __table_args__ = (Index("ix_manual_split_rule_videos_video_id", "video_id"),)


class CollectionGroupingDecision(Base):
    """Persistentní odpověď i manual authority pro collection grouping."""

    __tablename__ = "collection_grouping_decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    suggestion_key: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    state_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    target_collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_collections.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    # Historical snapshots only. Runtime authority never resolves these paths.
    target_collection_path: Mapped[str | None] = mapped_column(String, nullable=True)
    selected_title_paths_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_titles: Mapped[list[GroupingDecisionTitle]] = relationship(
        back_populates="decision", cascade="all, delete-orphan", passive_deletes=True,
        order_by="GroupingDecisionTitle.id",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    __table_args__ = (CheckConstraint(
        "decision IN ('separate','merged')",
        name="ck_collection_grouping_decision",
    ),)


class GroupingDecisionTitle(Base):
    """Current owner FK plus evidence retained when that owner disappears."""

    __tablename__ = "grouping_decision_titles"
    id: Mapped[int] = mapped_column(primary_key=True)
    decision_id: Mapped[int] = mapped_column(
        ForeignKey("collection_grouping_decisions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    catalog_title_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_titles.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    title_path_snapshot: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[CollectionGroupingDecision] = relationship(back_populates="selected_titles")
    __table_args__ = (UniqueConstraint("decision_id", "catalog_title_id"),)


class ExternalTitleLink(Base):
    __tablename__ = "external_title_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_title_id: Mapped[int] = mapped_column(ForeignKey("catalog_titles.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    external_id: Mapped[str] = mapped_column(String, nullable=False)
    external_url: Mapped[str | None] = mapped_column(String, nullable=True)
    match_method: Mapped[str] = mapped_column(String, nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Current relation of this confirmed link to its title; values and the
    # authority resolver live in app.metadata.link_lifecycle.
    lifecycle_state: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    __table_args__ = (
        UniqueConstraint("catalog_title_id", "provider", "external_id"),
        Index(
            "ux_external_title_primary", "catalog_title_id", unique=True,
            sqlite_where=(is_primary == True),  # noqa: E712
        ),
    )


class TitleMetadata(Base):
    __tablename__ = "title_metadata"
    catalog_title_id: Mapped[int] = mapped_column(ForeignKey("catalog_titles.id", ondelete="CASCADE"), primary_key=True)
    display_title: Mapped[str] = mapped_column(String, nullable=False)
    title_romaji: Mapped[str | None] = mapped_column(String, nullable=True)
    title_english: Mapped[str | None] = mapped_column(String, nullable=True)
    title_native: Mapped[str | None] = mapped_column(String, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    season: Mapped[str | None] = mapped_column(String, nullable=True)
    format: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    episode_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    genres_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    tags_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    synonyms_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    country_of_origin: Mapped[str | None] = mapped_column(String, nullable=True)
    is_adult: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    metadata_provider: Mapped[str | None] = mapped_column(String, nullable=True)
    metadata_external_id: Mapped[str | None] = mapped_column(String, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    metadata_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MetadataCandidate(Base):
    __tablename__ = "metadata_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_title_id: Mapped[int] = mapped_column(ForeignKey("catalog_titles.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    external_id: Mapped[str] = mapped_column(String, nullable=False)
    candidate_title: Mapped[str] = mapped_column(String, nullable=False)
    title_romaji: Mapped[str | None] = mapped_column(String, nullable=True)
    title_english: Mapped[str | None] = mapped_column(String, nullable=True)
    title_native: Mapped[str | None] = mapped_column(String, nullable=True)
    candidate_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    candidate_format: Mapped[str | None] = mapped_column(String, nullable=True)
    candidate_episode_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    site_url: Mapped[str | None] = mapped_column(String, nullable=True)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_reasons_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    raw_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("catalog_title_id", "provider", "external_id"),)


class Artwork(Base):
    __tablename__ = "artwork"
    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_title_id: Mapped[int] = mapped_column(ForeignKey("catalog_titles.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    external_id: Mapped[str] = mapped_column(String, nullable=False)
    artwork_type: Mapped[str] = mapped_column(String, nullable=False, default="cover", server_default="cover")
    remote_url: Mapped[str] = mapped_column(String, nullable=False)
    local_path: Mapped[str] = mapped_column(String, nullable=False)
    thumbnail_path: Mapped[str | None] = mapped_column(String, nullable=True)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    __table_args__ = (UniqueConstraint("catalog_title_id", "provider", "external_id", "artwork_type"),)


class FileHash(Base):
    __tablename__ = "file_hashes"

    relative_path: Mapped[str] = mapped_column(Text, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mtime_ns: Mapped[int] = mapped_column(Integer, nullable=False)
    ctime_ns: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        CheckConstraint("length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'",
                        name="ck_file_hash_sha256"),
        CheckConstraint("size_bytes >= 0", name="ck_file_hash_size"),
        Index("ix_file_hashes_sha256_size", "sha256", "size_bytes"),
    )


class AudioTrack(Base):
    __tablename__ = "audio_tracks"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    stream_index: Mapped[int] = mapped_column(Integer)
    codec: Mapped[str | None] = mapped_column(String, nullable=True)
    language: Mapped[str] = mapped_column(String, default="unknown")
    manual_language: Mapped[str | None] = mapped_column(String, nullable=True)
    __table_args__ = (UniqueConstraint("video_id", "stream_index"),)


class InternalSubtitle(Base):
    __tablename__ = "internal_subtitles"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    stream_index: Mapped[int] = mapped_column(Integer)
    codec: Mapped[str | None] = mapped_column(String, nullable=True)
    language: Mapped[str] = mapped_column(String, default="unknown")
    normalized_language: Mapped[str] = mapped_column(String, default="unknown", server_default="unknown")
    manual_language: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    __table_args__ = (UniqueConstraint("video_id", "stream_index"),)


class ExternalSubtitle(Base):
    __tablename__ = "external_subtitles"
    id: Mapped[int] = mapped_column(primary_key=True)
    relative_path: Mapped[str] = mapped_column(String)
    codec: Mapped[str] = mapped_column(String)
    language: Mapped[str] = mapped_column(String, default="unknown")
    normalized_language: Mapped[str] = mapped_column(String, default="unknown", server_default="unknown")
    manual_language: Mapped[str | None] = mapped_column(String, nullable=True)
    match_method: Mapped[str] = mapped_column(
        String, default="automatic", server_default="automatic", index=True,
    )
    # Candidate rejection is authority about the (physical subtitle, video)
    # pair, not a property of whichever transient row currently represents
    # the subtitle.  This mirrors UnresolvedExternalSubtitle's own field so a
    # detour through an automatic or manual match -- and back -- carries the
    # human decision forward instead of losing it with the deleted row.
    rejected_video_ids_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]",
    )
    compatibilities: Mapped[list[ExternalSubtitleCompatibility]] = relationship(
        back_populates="external_subtitle", cascade="all, delete-orphan"
    )
    __table_args__ = (
        UniqueConstraint("relative_path"),
        CheckConstraint(
            "match_method IN ('automatic','manual')",
            name="ck_external_subtitle_match_method",
        ),
    )


class ExternalSubtitleCompatibility(Base):
    """Compatibility authority between one physical subtitle asset and Video."""

    __tablename__ = "external_subtitle_compatibilities"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_subtitle_id: Mapped[int] = mapped_column(
        ForeignKey("external_subtitles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    match_method: Mapped[str] = mapped_column(String, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    external_subtitle: Mapped[ExternalSubtitle] = relationship(
        back_populates="compatibilities"
    )
    video: Mapped[Video] = relationship(
        back_populates="external_subtitle_compatibilities"
    )

    __table_args__ = (
        UniqueConstraint(
            "external_subtitle_id",
            "video_id",
            name="uq_external_subtitle_compatibility_pair",
        ),
        CheckConstraint(
            "status IN "
            "('automatic_match','confirmed_compatible','confirmed_incompatible')",
            name="ck_external_subtitle_compatibility_status",
        ),
        CheckConstraint(
            "match_method IN ('filename','manual','legacy_backfill')",
            name="ck_external_subtitle_compatibility_match_method",
        ),
        CheckConstraint(
            "(status = 'automatic_match' AND verified_at IS NULL) OR "
            "(status IN ('confirmed_compatible','confirmed_incompatible') "
            "AND verified_at IS NOT NULL)",
            name="ck_external_subtitle_compatibility_verification",
        ),
    )


class UnresolvedExternalSubtitle(Base):
    __tablename__ = "unresolved_external_subtitles"
    id: Mapped[int] = mapped_column(primary_key=True)
    relative_path: Mapped[str] = mapped_column(String, unique=True, index=True)
    filename: Mapped[str] = mapped_column(String)
    extension: Mapped[str] = mapped_column(String)
    language: Mapped[str] = mapped_column(String, default="unknown")
    normalized_language: Mapped[str] = mapped_column(
        String, default="unknown", server_default="unknown",
    )
    status: Mapped[str] = mapped_column(
        String, default="unresolved", server_default="unresolved", index=True,
    )
    rejected_video_ids_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
    )
    __table_args__ = (CheckConstraint(
        "status IN ('unresolved','confirmed_no_match')",
        name="ck_unresolved_external_subtitle_status",
    ),)
