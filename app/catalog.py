from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import PurePosixPath
import re
from types import MappingProxyType
from typing import Literal
import unicodedata

from .video_paths import current_physical_filename
from .hierarchy_authority import manual_hierarchy_snapshot_is_complete
from .hierarchy_types import (
    MAIN_CONTENT_PART_TYPES,
    SUPPLEMENTARY_PART_TYPES,
    VIDEO_CONTENT_TYPE_LABELS,
)
from .models import (
    AudioTrack, CatalogCollection, CatalogTitle, ExternalSubtitle,
    InternalSubtitle, Video,
)
from .title_order import catalog_title_sort_key

LANGUAGE_ALIASES = {
    "cs": "cs", "cze": "cs", "ces": "cs", "czech": "cs", "čeština": "cs",
    "sk": "sk", "slk": "sk", "slo": "sk", "slovak": "sk", "slovenčina": "sk",
    "en": "en", "eng": "en", "english": "en",
    "de": "deu", "deu": "deu", "ger": "deu", "german": "deu",
    "fr": "fra", "fra": "fra", "fre": "fra", "french": "fra",
    "es": "spa", "spa": "spa", "spanish": "spa",
    "it": "ita", "ita": "ita", "italian": "ita",
    "ja": "ja", "jpn": "ja", "japanese": "ja",
    "ko": "kor", "kor": "kor", "korean": "kor",
    "zh": "zho", "zho": "zho", "chi": "zho", "chinese": "zho",
    "pl": "pol", "pol": "pol", "polish": "pol",
    "ru": "rus", "rus": "rus", "russian": "rus",
    "uk": "ukr", "ukr": "ukr", "ukrainian": "ukr",
    "pt": "por", "por": "por", "portuguese": "por",
    "hu": "hun", "hun": "hun", "hungarian": "hun",
}

SUPPLEMENTARY_SUBTYPE_ALIASES = {
    "oad": "ova",
    "specials": "special",
    "previews": "preview",
    "pv": "preview",
    "recaps": "recap",
    "bonuses": "bonus",
    "extra": "bonus",
    "extras": "bonus",
}
SUPPLEMENTARY_SUBTYPE_TO_FILE_TYPE = {
    "ova": "ova",
    "special": "special",
    "op": "op",
    "ed": "ed",
    "ncop": "ncop",
    "nced": "nced",
    "recap": "recap",
    "preview": "pv",
    "bonus": "bonus",
    "cm": "cm",
    "menu": "menu",
}
FILE_TYPE_TO_SUPPLEMENTARY_SUBTYPE = {
    file_type: subtype
    for subtype, file_type in SUPPLEMENTARY_SUBTYPE_TO_FILE_TYPE.items()
}
VIDEO_FILE_TYPES = frozenset({
    "episode", "other", *SUPPLEMENTARY_SUBTYPE_TO_FILE_TYPE.values(),
})
BRACKETED_UNKNOWN_IV_SEQUENCE = re.compile(r"\[\s*IV\s*\d{1,3}\s*\]", re.IGNORECASE)


def normalize_supplementary_subtype(value: str) -> str:
    normalized = value.casefold()
    return SUPPLEMENTARY_SUBTYPE_ALIASES.get(normalized, normalized)


def normalize_language(language: str | None, title: str | None = None) -> str:
    raw = (language or "").strip().casefold().replace("_", "-")
    raw = raw.split("-", 1)[0]
    if raw and raw not in {"und", "unk", "unknown", "n/a", "none"}:
        normalized = LANGUAGE_ALIASES.get(raw)
        if normalized:
            return normalized

    title_text = (title or "").casefold()
    for word, normalized in (("english", "en"), ("czech", "cs"), ("slovak", "sk")):
        if word in title_text:
            return normalized
    return "unknown"


def classify_video(relative_path: str) -> str:
    value = relative_path.casefold()
    tokens = re.sub(r"[^a-z0-9]+", " ", value).split()
    token_set = set(tokens)
    compact = re.sub(r"[^a-z0-9]+", "", value)
    supplementary = detect_episode_number(PurePosixPath(relative_path).name)
    if supplementary.is_supplementary and supplementary.supplementary_type:
        return SUPPLEMENTARY_SUBTYPE_TO_FILE_TYPE[supplementary.supplementary_type]
    # IV is a real library marker with unknown semantics.  Keep it in review
    # instead of allowing a broad parent-directory hint to invent a subtype.
    if BRACKETED_UNKNOWN_IV_SEQUENCE.search(PurePosixPath(relative_path).stem):
        return "other"
    if "ncop" in compact or "creditlessopening" in compact:
        return "ncop"
    if "nced" in compact or "creditlessending" in compact:
        return "nced"
    if "ova" in token_set or "oad" in token_set:
        return "ova"
    if "special" in token_set or "specials" in token_set or "sp" in token_set:
        return "special"
    if "op" in token_set:
        return "op"
    if "ed" in token_set:
        return "ed"
    if "recap" in token_set or "recaps" in token_set:
        return "recap"
    if "bonus" in token_set or "bonuses" in token_set:
        return "bonus"
    if token_set & {"short", "shorts", "extra", "extras"}:
        return "other"
    if "pv" in token_set or "preview" in token_set or "trailer" in token_set:
        return "pv"
    if "cm" in token_set or "commercial" in token_set:
        return "cm"
    if "menu" in token_set:
        return "menu"
    filename = value.rsplit("/", 1)[-1]
    detection = detect_episode_number(filename)
    if detection.is_nonstandard:
        return "other"
    if "episode" in token_set or detection.is_standard:
        return "episode"
    return "other"


@dataclass(frozen=True)
class TranslationStatus:
    has_cs: bool
    has_sk: bool
    has_cs_or_sk: bool
    subtitle_source: str | None
    has_unknown: bool
    automatic_has_cs: bool
    automatic_has_sk: bool


AudioStatus = Literal["japanese", "english_only", "other_known", "unknown", "no_audio"]
SubtitleStatus = Literal["preferred", "fallback_internal_en", "missing"]
CsSkSubtitlePriority = Literal["none", "normal", "high"]
SubtitleSource = Literal["internal", "external", "hardsub"]


@dataclass(frozen=True)
class AudioLanguageTrack:
    stream_index: int
    codec: str | None
    raw_language: str
    detected_language: str
    manual_language: str | None
    effective_language: str


@dataclass(frozen=True)
class VideoLanguageProfile:
    audio_tracks: tuple[AudioLanguageTrack, ...]
    audio_languages: tuple[str, ...]
    audio_status: AudioStatus
    has_japanese_audio: bool
    internal_subtitle_languages: frozenset[str]
    external_subtitle_languages: frozenset[str]
    hardsub_languages: frozenset[str]
    sources_by_language: Mapping[str, frozenset[SubtitleSource]]
    has_cs: bool
    has_sk: bool
    has_cs_or_sk: bool
    has_en: bool
    has_internal_english_subtitles: bool
    has_unknown_subtitle_language: bool
    subtitle_status: SubtitleStatus
    needs_cs_sk_subtitles: bool
    cs_sk_subtitle_priority: CsSkSubtitlePriority


@dataclass(frozen=True)
class _SubtitleLanguageProfile:
    internal_languages: frozenset[str]
    external_languages: frozenset[str]
    hardsub_languages: frozenset[str]
    sources_by_language: Mapping[str, frozenset[SubtitleSource]]
    has_cs: bool
    has_sk: bool
    has_cs_or_sk: bool
    has_en: bool
    has_unknown: bool
    status: SubtitleStatus
    needs_cs_sk: bool
    priority: CsSkSubtitlePriority


@dataclass(frozen=True)
class SubtitleTrackDisplay:
    label: str
    details: str


SUBTITLE_LANGUAGE_LABELS = {
    "cs": "CZ", "sk": "SK", "en": "EN", "deu": "DE", "fra": "FR",
    "spa": "ES", "ita": "IT", "ja": "JA", "kor": "KO", "zho": "ZH",
    "pol": "PL", "rus": "RU", "ukr": "UK", "por": "PT", "hun": "HU",
    "unknown": "?",
}
LANGUAGE_DISPLAY_NAMES = {
    "cs": "Čeština", "sk": "Slovenština", "en": "Angličtina",
    "deu": "Němčina", "fra": "Francouzština", "spa": "Španělština",
    "ita": "Italština", "ja": "Japonština", "kor": "Korejština",
    "zho": "Čínština", "pol": "Polština", "rus": "Ruština",
    "ukr": "Ukrajinština", "por": "Portugalština", "hun": "Maďarština",
    "unknown": "Neznámý jazyk",
}
LANGUAGE_DISPLAY_LABELS = {
    language: f"{short_label} – {LANGUAGE_DISPLAY_NAMES[language]}"
    for language, short_label in SUBTITLE_LANGUAGE_LABELS.items()
}
MANUAL_LANGUAGE_CHOICES = tuple(
    (language, LANGUAGE_DISPLAY_LABELS[language])
    for language in (
        "cs", "sk", "en", "ja", "deu", "fra", "spa", "ita", "kor", "zho",
        "pol", "rus", "ukr", "por", "hun", "unknown",
    )
)
UNKNOWN_LANGUAGE_VALUES = {"und", "unk", "unknown", "n/a", "none"}

ROOT_FOLDER = "."
ROOT_VIDEO_GROUP_LABEL = "Nezařazená videa z kořene knihovny"
PHYSICAL_ROOT_VIDEO_GROUP_LABEL = "Videa v kořeni knihovny"


TITLE_NAME_PREFERENCES = ("romaji", "english", "native")
TITLE_NAME_PREFERENCE_LABELS = {
    "romaji": "Romaji",
    "english": "Anglický",
    "native": "Originální",
}


def normalize_title_name_preference(value: object, default: str = "romaji") -> str:
    normalized_default = str(default or "romaji").strip().casefold()
    if normalized_default not in TITLE_NAME_PREFERENCES:
        normalized_default = "romaji"
    normalized = str(value or "").strip().casefold()
    return normalized if normalized in TITLE_NAME_PREFERENCES else normalized_default


def filename_display_title(filename: str) -> str | None:
    """Odstraní pouze suffix epizody, který bezpečně rozpoznal episode parser."""
    detection = detect_episode_number(filename)
    if detection.kind == "unknown":
        return None
    stem = PurePosixPath(filename).stem.strip()
    match = (
        DISPLAY_TITLE_OVA_PART_SUFFIX.fullmatch(stem)
        or DISPLAY_TITLE_EPISODE_SUFFIX.fullmatch(stem)
    )
    if match is None:
        return None
    candidate = match.group("title").strip().rstrip("-_. ").strip()
    if candidate.casefold() in {"episode", "ep", "e"}:
        return None
    return candidate if len(candidate) >= 2 else None


def title_filename_display_title(videos: Iterable[Video]) -> str | None:
    """Vrátí shodný bezpečný prefix epizodních filename, jinak žádný odhad."""
    candidates = [
        candidate
        for video in videos
        if (candidate := filename_display_title(video.filename)) is not None
    ]
    if not candidates:
        return None
    normalized = {normalize_title(candidate) for candidate in candidates}
    return candidates[0] if len(normalized) == 1 else None


def _catalog_title_explicit_display_title(
    title: CatalogTitle, preference: object,
) -> str | None:
    """Vrátí ruční nebo metadata název bez lokálních fallbacků."""
    manual = (title.manual_display_title or "").strip()
    if manual:
        return manual
    metadata = title.metadata_record
    if metadata is not None:
        preferred = normalize_title_name_preference(preference)
        orders = {
            "english": ("title_english", "title_romaji", "title_native"),
            "romaji": ("title_romaji", "title_english", "title_native"),
            "native": ("title_native", "title_romaji", "title_english"),
        }
        for field in orders[preferred]:
            value = (getattr(metadata, field, None) or "").strip()
            if value:
                return value
        legacy_display = (metadata.display_title or "").strip()
        if legacy_display:
            return legacy_display
    return None


def catalog_title_display_title(
    title: CatalogTitle, preference: object = "romaji",
    *, videos: Iterable[Video] | None = None,
) -> str:
    """Vrátí prezentační název bez změny lokální identity nebo metadat."""
    explicit = _catalog_title_explicit_display_title(title, preference)
    if explicit:
        return explicit
    local = (title.local_title or "").strip()
    if (
        local
        and manual_hierarchy_snapshot_is_complete(title)
        and title.effective_part_type in SUPPLEMENTARY_PART_TYPES
    ):
        return local
    filename_title = title_filename_display_title(
        videos if videos is not None else title.videos
    )
    if filename_title:
        return filename_title
    return local or "Titul bez názvu"


COLLECTION_STRUCTURAL_PART_SUFFIX = re.compile(
    r"^(?P<base>.+?)(?:\s+[-–—:]\s*|\s+)part\s+(?P<number>[1-9]\d*)\s*$",
    re.IGNORECASE,
)


def _collection_structural_part_suffix(value: str) -> tuple[str, int] | None:
    match = COLLECTION_STRUCTURAL_PART_SUFFIX.fullmatch(value.strip())
    if match is None:
        return None
    base = match.group("base").strip()
    return (base, int(match.group("number"))) if base else None


def catalog_collection_display_title(
    collection: CatalogCollection, preference: object = "romaji",
    *, titles: Iterable[CatalogTitle] | None = None,
) -> str:
    """Vrátí hlavní název kolekce z ruční volby, metadat nebo lokální identity."""
    manual = (collection.manual_display_title or "").strip()
    if manual:
        return manual

    candidates: dict[tuple[str, int], CatalogTitle] = {}
    for title in collection.titles if titles is None else titles:
        # Callers can intentionally pass a detached read model.  The persisted
        # FK is sufficient for membership; the instance dictionary preserves
        # transient/pending object identity without initiating a lazy load.
        loaded_collection = title.__dict__.get("collection")
        belongs_to_collection = (
            (
                collection.id is not None
                and title.catalog_collection_id is not None
                and title.catalog_collection_id == collection.id
            )
            or loaded_collection is collection
        )
        if not belongs_to_collection:
            continue
        key = ("db", title.id) if title.id is not None else ("object", id(title))
        candidates[key] = title
    ordered = sorted(
        candidates.values(),
        key=catalog_title_sort_key,
    )
    primary_titles = [
        title for title in ordered
        if title.effective_part_type in MAIN_CONTENT_PART_TYPES
    ]
    identity_titles = (
        primary_titles
        if primary_titles
        else ordered if len(ordered) == 1 else ()
    )
    explicit_titles = [
        (title, explicit)
        for title in identity_titles
        if (explicit := _catalog_title_explicit_display_title(title, preference))
    ]
    sibling_part_numbers: dict[str, set[int]] = {}
    for _, explicit in explicit_titles:
        suffix = _collection_structural_part_suffix(explicit)
        if suffix is not None:
            base, number = suffix
            sibling_part_numbers.setdefault(
                " ".join(base.casefold().split()), set()
            ).add(number)

    for title, explicit in explicit_titles:
        suffix = _collection_structural_part_suffix(explicit)
        if suffix is not None:
            base, _ = suffix
            sibling_confirms_parts = len(sibling_part_numbers.get(
                " ".join(base.casefold().split()), set()
            )) >= 2
            if title.effective_part_type in {"part", "cour"} or sibling_confirms_parts:
                return base
        return explicit

    local = (collection.local_title or "").strip()
    return local or "Kolekce bez názvu"


def catalog_title_series_label(title: CatalogTitle) -> str:
    """Vrátí popisek části výhradně z hierarchie CatalogTitle."""
    part_type = title.effective_part_type
    if part_type == "part":
        # Part identity is composed from two independent numeric axes.  A
        # legacy season_label_manual such as "Part 2" must not masquerade as
        # the season scope.
        season_label = (
            f"S{title.effective_season_number}"
            if title.effective_season_number is not None else None
        )
        part_label = (
            f"Part {title.effective_part_number}"
            if title.effective_part_number is not None else None
        )
        return " · ".join(
            value for value in (season_label, part_label) if value
        ) or "—"
    season_label = title.effective_season_label or (
        f"S{title.effective_season_number}"
        if title.effective_season_number is not None else None
    )
    if part_type == "season":
        part_label = (
            f"Part {title.effective_part_number}"
            if title.effective_part_number is not None else None
        )
        return " · ".join(
            value for value in (season_label, part_label) if value
        ) or "—"
    if part_type == "cour" and title.effective_part_number is not None:
        return f"Cour {title.effective_part_number}"
    structural_label = {
        "film": "Film", "ova": "OVA", "special": "Special",
        "preview": "Preview", "recap": "Recap", "bonus": "Bonus",
        "other": "Jiné",
        "migration_review": "Kontrola migrace",
    }.get(title.effective_part_type, "—")
    if structural_label == "—":
        return season_label or structural_label
    return " · ".join((structural_label, season_label)) if season_label else structural_label


def language_display_label(
    language: str | None, *, include_name: bool = False,
) -> str:
    normalized = normalize_language(language)
    labels = LANGUAGE_DISPLAY_LABELS if include_name else SUBTITLE_LANGUAGE_LABELS
    return labels.get(
        normalized, labels["unknown"],
    )


def _normalize_manual_language(language: str | None) -> str | None:
    raw = (language or "").strip().casefold().replace("_", "-")
    if not raw:
        return None
    canonical = normalize_language(raw)
    if canonical == "unknown" and raw not in UNKNOWN_LANGUAGE_VALUES:
        raise ValueError("Neplatný jazyk")
    return canonical


def detected_audio_track_language(track: AudioTrack) -> str:
    return normalize_language(track.language)


def effective_audio_track_language(track: AudioTrack) -> str:
    if track.manual_language is not None:
        return normalize_language(track.manual_language)
    return detected_audio_track_language(track)


def set_audio_track_manual_language(
    track: AudioTrack, language: str | None,
) -> None:
    track.manual_language = _normalize_manual_language(language)


def detected_external_subtitle_language(subtitle: ExternalSubtitle) -> str:
    """Return the scanner-owned language without consulting manual authority."""
    return normalize_language(subtitle.normalized_language or subtitle.language)


def effective_external_subtitle_language(subtitle: ExternalSubtitle) -> str:
    """Resolve manual language authority before scanner-owned detection."""
    if subtitle.manual_language is not None:
        return normalize_language(subtitle.manual_language)
    return detected_external_subtitle_language(subtitle)


def set_external_subtitle_manual_language(
    subtitle: ExternalSubtitle, language: str | None,
) -> None:
    """Set a normalized manual language, or clear it to restore detection."""
    subtitle.manual_language = _normalize_manual_language(language)


def effective_internal_subtitle_language(track: InternalSubtitle) -> str:
    if track.manual_language is not None:
        return normalize_language(track.manual_language)
    return normalize_language(track.normalized_language, track.title)


def set_internal_subtitle_manual_language(
    track: InternalSubtitle, language: str | None,
) -> None:
    """Set human language authority without mutating scanner evidence."""
    track.manual_language = _normalize_manual_language(language)


def effective_external_subtitles_for_video(
    video: Video,
) -> tuple[ExternalSubtitle, ...]:
    """Read M:N compatibility authority without a legacy ``video_id`` fallback."""
    # Local import avoids the catalog -> numbering -> catalog import cycle.
    from .external_subtitle_compatibility import (
        effective_external_subtitles_for_video as resolve,
    )

    return resolve(video)


def subtitle_track_display(video: Video) -> list[SubtitleTrackDisplay]:
    """Sloučí interní a externí subtitle tracky do unikátních čitelných položek."""
    grouped: dict[tuple[str, str], list[str]] = {}
    tracks = [
        ("interní", track) for track in video.internal_subtitles
    ] + [
        ("externí", track) for track in effective_external_subtitles_for_video(video)
    ]
    for source, track in tracks:
        effective_language = (
            effective_internal_subtitle_language(track)
            if source == "interní"
            else effective_external_subtitle_language(track)
        )
        language = language_display_label(effective_language)
        codec = (track.codec or "").strip().upper()
        key = (language, codec)
        raw_language = (track.language or "unknown").strip() or "unknown"
        detail = f"{source}: raw={raw_language}, codec={track.codec or '?'}"
        if source == "interní" and getattr(track, "title", None):
            detail += f", název={track.title}"
        if source == "externí":
            detected = detected_external_subtitle_language(track)
            detail += f", cesta={track.relative_path}, automaticky={detected}"
            if track.manual_language is not None:
                detail += f", ručně={effective_language}"
        grouped.setdefault(key, []).append(detail)
    return [
        SubtitleTrackDisplay(
            label=f"{language} ({codec})" if codec else language,
            details="; ".join(details),
        )
        for (language, codec), details in grouped.items()
    ]


def is_root_video(video: Video) -> bool:
    return len(PurePosixPath(video.relative_path).parts) == 1


def meaningful_root_collection(video: Video) -> CatalogCollection | None:
    if not is_root_video(video):
        return None
    candidates = (
        video.catalog_title.collection if video.catalog_title else None,
        video.catalog_collection,
    )
    return next(
        (collection for collection in candidates if collection and collection.relative_root_path != ROOT_FOLDER),
        None,
    )


def has_meaningful_root_assignment(video: Video) -> bool:
    return meaningful_root_collection(video) is not None


def manual_hardsub_state(video: Video) -> str:
    if video.manual_hardsub_verified_at is None:
        return "unknown"
    return "yes" if video.manual_hardsub_cs or video.manual_hardsub_sk else "no"


def _build_subtitle_language_profile(video: Video) -> _SubtitleLanguageProfile:
    internal_languages = frozenset(
        effective_internal_subtitle_language(track)
        for track in video.internal_subtitles
    )
    external_languages = frozenset(
        effective_external_subtitle_language(track)
        for track in effective_external_subtitles_for_video(video)
    )

    # translation_status() historicky započítává uložené ruční příznaky i u
    # legacy řádku bez timestampu. Profil tento význam existujících dat nemění.
    hardsub_languages = frozenset(
        language
        for language, enabled in (
            ("cs", video.manual_hardsub_cs),
            ("sk", video.manual_hardsub_sk),
        )
        if enabled
    )

    mutable_sources: dict[str, set[SubtitleSource]] = {}
    for language in internal_languages:
        mutable_sources.setdefault(language, set()).add("internal")
    for language in external_languages:
        mutable_sources.setdefault(language, set()).add("external")
    for language in hardsub_languages:
        mutable_sources.setdefault(language, set()).add("hardsub")
    sources_by_language = {
        language: frozenset(sources)
        for language, sources in mutable_sources.items()
    }

    has_cs = "cs" in sources_by_language
    has_sk = "sk" in sources_by_language
    has_cs_or_sk = has_cs or has_sk
    # EN fallback je záměrně pouze interní subtitle stream.
    has_en = "en" in internal_languages
    has_unknown = "unknown" in internal_languages or "unknown" in external_languages

    if has_cs_or_sk:
        status: SubtitleStatus = "preferred"
        priority: CsSkSubtitlePriority = "none"
    elif has_en:
        status = "fallback_internal_en"
        priority = "normal"
    else:
        status = "missing"
        priority = "high"

    return _SubtitleLanguageProfile(
        internal_languages=internal_languages,
        external_languages=external_languages,
        hardsub_languages=hardsub_languages,
        sources_by_language=sources_by_language,
        has_cs=has_cs,
        has_sk=has_sk,
        has_cs_or_sk=has_cs_or_sk,
        has_en=has_en,
        has_unknown=has_unknown,
        status=status,
        needs_cs_sk=not has_cs_or_sk,
        priority=priority,
    )


def build_video_language_profile(video: Video) -> VideoLanguageProfile:
    """Odvodí jazykový stav videa bez zápisu nebo změny databázových entit."""
    audio_tracks = tuple(
        AudioLanguageTrack(
            stream_index=track.stream_index,
            codec=track.codec,
            raw_language=track.language or "unknown",
            detected_language=detected_audio_track_language(track),
            manual_language=track.manual_language,
            effective_language=effective_audio_track_language(track),
        )
        for track in sorted(video.audio_tracks, key=lambda item: item.stream_index)
    )
    return build_video_language_profile_from_evidence(
        video,
        audio_tracks=audio_tracks,
        internal_languages=(
            effective_internal_subtitle_language(track)
            for track in video.internal_subtitles
        ),
        external_languages=(
            effective_external_subtitle_language(track)
            for track in effective_external_subtitles_for_video(video)
        ),
    )


def build_video_language_profile_from_evidence(
    video: Video,
    *,
    audio_tracks: Iterable[AudioLanguageTrack],
    internal_languages: Iterable[str],
    external_languages: Iterable[str],
) -> VideoLanguageProfile:
    """Build a language profile from request-batched scalar evidence."""
    audio_tracks = tuple(sorted(
        audio_tracks, key=lambda track: track.stream_index,
    ))
    audio_languages = tuple(dict.fromkeys(
        track.effective_language for track in audio_tracks
    ))
    if "ja" in audio_languages:
        audio_status: AudioStatus = "japanese"
    elif not audio_tracks:
        audio_status = "no_audio"
    elif "unknown" in audio_languages:
        audio_status = "unknown"
    elif set(audio_languages) == {"en"}:
        audio_status = "english_only"
    else:
        audio_status = "other_known"

    internal = frozenset(internal_languages)
    external = frozenset(external_languages)
    hardsub = frozenset(
        language
        for language, enabled in (
            ("cs", video.manual_hardsub_cs),
            ("sk", video.manual_hardsub_sk),
        )
        if enabled
    )
    mutable_sources: dict[str, set[SubtitleSource]] = {}
    for language in internal:
        mutable_sources.setdefault(language, set()).add("internal")
    for language in external:
        mutable_sources.setdefault(language, set()).add("external")
    for language in hardsub:
        mutable_sources.setdefault(language, set()).add("hardsub")
    sources = {
        language: frozenset(values)
        for language, values in mutable_sources.items()
    }
    has_cs = "cs" in sources
    has_sk = "sk" in sources
    has_cs_or_sk = has_cs or has_sk
    has_en = "en" in internal
    has_unknown = "unknown" in internal or "unknown" in external
    subtitle_status: SubtitleStatus = (
        "preferred" if has_cs_or_sk
        else "fallback_internal_en" if has_en
        else "missing"
    )
    priority: CsSkSubtitlePriority = (
        "none" if has_cs_or_sk else "normal" if has_en else "high"
    )

    return VideoLanguageProfile(
        audio_tracks=audio_tracks,
        audio_languages=audio_languages,
        audio_status=audio_status,
        has_japanese_audio=audio_status == "japanese",
        internal_subtitle_languages=internal,
        external_subtitle_languages=external,
        hardsub_languages=hardsub,
        sources_by_language=sources,
        has_cs=has_cs,
        has_sk=has_sk,
        has_cs_or_sk=has_cs_or_sk,
        has_en=has_en,
        has_internal_english_subtitles=has_en,
        has_unknown_subtitle_language=has_unknown,
        subtitle_status=subtitle_status,
        needs_cs_sk_subtitles=not has_cs_or_sk,
        cs_sk_subtitle_priority=priority,
    )


def translation_status(video: Video) -> TranslationStatus:
    profile = _build_subtitle_language_profile(video)
    internal = profile.internal_languages
    external = profile.external_languages
    detected_external = {
        detected_external_subtitle_language(track)
        for track in effective_external_subtitles_for_video(video)
    }
    target = {"cs", "sk"}
    internal_target = bool(internal & target)
    external_target = bool(external & target)
    source = "both" if internal_target and external_target else "internal" if internal_target else "external" if external_target else None
    automatic_has_cs = "cs" in internal or "cs" in detected_external
    automatic_has_sk = "sk" in internal or "sk" in detected_external
    return TranslationStatus(
        has_cs=profile.has_cs,
        has_sk=profile.has_sk,
        has_cs_or_sk=profile.has_cs_or_sk,
        subtitle_source=source,
        has_unknown=profile.has_unknown,
        automatic_has_cs=automatic_has_cs,
        automatic_has_sk=automatic_has_sk,
    )


def translation_status_from_language_evidence(
    video: Video,
    *,
    internal_languages: Iterable[str],
    external_languages: Iterable[str],
    detected_external_languages: Iterable[str],
) -> TranslationStatus:
    """Build the same read model from batched scalar query evidence.

    Catalog overview pages do not need thousands of subtitle ORM objects.  This
    projection preserves the public/manual language semantics while allowing a
    request to load only the few scalar columns used by its counters/search.
    """
    internal = frozenset(internal_languages)
    external = frozenset(external_languages)
    detected_external = frozenset(detected_external_languages)
    hardsub = {
        language
        for language, enabled in (
            ("cs", video.manual_hardsub_cs),
            ("sk", video.manual_hardsub_sk),
        )
        if enabled
    }
    effective = internal | external | hardsub
    internal_target = bool(internal & {"cs", "sk"})
    external_target = bool(external & {"cs", "sk"})
    source = (
        "both" if internal_target and external_target
        else "internal" if internal_target
        else "external" if external_target
        else None
    )
    return TranslationStatus(
        has_cs="cs" in effective,
        has_sk="sk" in effective,
        has_cs_or_sk=bool(effective & {"cs", "sk"}),
        subtitle_source=source,
        has_unknown="unknown" in internal or "unknown" in external,
        automatic_has_cs="cs" in internal or "cs" in detected_external,
        automatic_has_sk="sk" in internal or "sk" in detected_external,
    )


GENERIC_ROOTS = {"anime", "library", "media", "videos", "video"}
STRUCTURAL_DIRECTORY = re.compile(
    r"^(?:(?:s[ée]rie|series|season)\s*[-_. ]*\d+|s\s*[-_. ]*\d+)"
    r"(?:\s+(?:shorts?|specials?|sps?|ova|oad|extras?|bonus(?:es)?|nc|ncop|nced|"
    r"op|ed|previews?|recaps?|movies?|films?|pv|cm\s*[&+]\s*pv))?"
    r"(?:\s*(?:\([^)]*\)|[A-Z]\d{2}(?:-[A-Z]\d{2})?))?$"
    r"|^(?:(?:cour|part)\s*[-_. ]*\d+)"
    r"(?:\s*(?:\([^)]*\)|[A-Z]\d{2}(?:-[A-Z]\d{2})?))?$"
    r"|^(?:shorts?|specials?|sps?|extras?|bonus(?:es)?|ova|oad|nc|ncop|nced|op|ed|"
    r"previews?|recaps?|movies?|films?|pv|cm\s*[&+]\s*pv)"
    r"(?:\s*(?:\([^)]*\)|[A-Z]\d{2}(?:-[A-Z]\d{2})?))?$",
    re.IGNORECASE,
)


def is_technical_series_directory(name: str) -> bool:
    return STRUCTURAL_DIRECTORY.fullmatch(name.strip()) is not None


@dataclass(frozen=True)
class SeriesIdentity:
    name: str
    relative_path: str


def determine_parent_series(relative_path: str) -> SeriesIdentity:
    all_directories = list(PurePosixPath(relative_path).parts[:-1])
    first_meaningful = 0
    while (
        first_meaningful < len(all_directories)
        and all_directories[first_meaningful].casefold() in GENERIC_ROOTS
    ):
        first_meaningful += 1
    directories = all_directories[first_meaningful:]
    if not directories:
        return SeriesIdentity("Knihovna", ".")

    structural_index = next(
        (index for index, name in enumerate(directories) if is_technical_series_directory(name)),
        None,
    )
    if structural_index is not None:
        actual_series_index = first_meaningful + structural_index - 1
        while (
            actual_series_index >= 0
            and is_technical_series_directory(all_directories[actual_series_index])
        ):
            actual_series_index -= 1
        if actual_series_index < 0:
            return SeriesIdentity("Knihovna", ".")
    else:
        actual_series_index = len(all_directories) - 1
    selected = all_directories[:actual_series_index + 1]
    return SeriesIdentity(all_directories[actual_series_index], PurePosixPath(*selected).as_posix())


def normalize_title(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(
        re.sub(r"[^a-z0-9]+", " ", "".join(
            character for character in normalized if not unicodedata.combining(character)
        )).split()
    )


@dataclass
class SeriesSummary:
    name: str
    relative_path: str
    catalog_title_id: int | None = None
    catalog_collection_id: int | None = None
    metadata_status: str = "unlinked"
    metadata_ok: bool = False
    is_root_group: bool = False
    part_ids: set[int] = field(default_factory=set)
    linked_part_ids: set[int] = field(default_factory=set)
    total: int = 0
    problematic: int = 0
    unknown: int = 0
    episodes: int = 0
    variants: int = 0
    bonus: int = 0
    cs: int = 0
    sk: int = 0
    missing: int = 0
    matched: int = 0
    translated_count: int = 0

    @property
    def translated(self) -> int:
        return self.translated_count

    @property
    def parts(self) -> int:
        return len(self.part_ids) or 1

    @property
    def linked_parts(self) -> int:
        return len(self.linked_part_ids)


@dataclass
class CatalogResults:
    groups: list[SeriesSummary]
    videos_by_title: dict[str, list[Video]]
    query: str
    sort: str
    direction: str

    @property
    def video_count(self) -> int:
        return sum(len(videos) for videos in self.videos_by_title.values())


@dataclass(frozen=True)
class CatalogRequestIndex:
    """Immutable derived facts shared by one catalog-style request."""

    detections: Mapping[Video, EpisodeNumberDetection]
    translation_statuses: Mapping[Video, TranslationStatus]
    external_subtitle_paths: Mapping[Video, tuple[str, ...]]


def build_catalog_request_index(
    videos: Iterable[Video],
    *,
    translation_statuses: Mapping[Video, TranslationStatus] | None = None,
    external_subtitle_paths: Mapping[Video, tuple[str, ...]] | None = None,
) -> CatalogRequestIndex:
    """Parse and resolve language state once per physical Video for this request."""
    video_list = tuple(videos)
    return CatalogRequestIndex(
        detections=MappingProxyType({
            video: detect_episode_number(video.filename) for video in video_list
        }),
        translation_statuses=MappingProxyType(
            dict(translation_statuses)
            if translation_statuses is not None else {
                video: translation_status(video) for video in video_list
            }
        ),
        external_subtitle_paths=MappingProxyType(
            dict(external_subtitle_paths)
            if external_subtitle_paths is not None else {
                video: tuple(
                    subtitle.relative_path
                    for subtitle in effective_external_subtitles_for_video(video)
                )
                for video in video_list
            }
        ),
    )


FILTER_LABELS = {
    "all": "Všechna videa",
    "only-cs": "Pouze CZ",
    "only-sk": "Pouze SK",
    "both": "CZ i SK",
    "missing": "Bez CZ/SK",
    "unknown": "Neznámé titulky",
    "episodes": "Běžné epizody",
    "films": "Filmy",
    "bonus": "Bonusová / ostatní videa",
    "type-special": "Specials",
    "type-ova": "OVA",
    "type-op": "OP",
    "type-ed": "ED",
    "type-ncop": "NCOP",
    "type-nced": "NCED",
    "type-recap": "Recap",
    "type-pv": "PV",
    "type-bonus": "Bonus",
    "type-cm": "CM",
    "type-menu": "Menu",
    "type-other": "Ostatní",
    "unassigned": "Nezařazená videa",
    "hierarchy-conflict": "Konflikt hierarchie",
    "hierarchy-review": "Hierarchie ke kontrole",
    "all-duplicates": "Všechny duplicity",
    "manual-duplicate-suspected": "Ruční podezření na duplicitu",
}


def unresolved_duplicate_video_ids(videos: Iterable[Video]) -> set[int]:
    """Return current unresolved duplicate members using the numbering workflow."""
    # Local import avoids the catalog <-> numbering module cycle. The actual
    # duplicate rules deliberately remain owned by unresolved_duplicate_groups.
    from .numbering import unresolved_duplicate_groups

    videos_by_title: dict[int, list[Video]] = {}
    for video in videos:
        if video.catalog_title_id is not None:
            videos_by_title.setdefault(video.catalog_title_id, []).append(video)
    return {
        video.id
        for title_videos_list in videos_by_title.values()
        for group in unresolved_duplicate_groups(title_videos_list)
        for video in group.videos
        if video.id is not None
    }


def hierarchy_video_content_type(video: Video) -> str | None:
    """Project an exact supplementary type from the current title hierarchy."""
    title = video.catalog_title
    if (
        title is not None
        and title.effective_part_type in SUPPLEMENTARY_PART_TYPES
    ):
        return title.effective_part_type
    return None


def effective_video_content_type(
    video: Video, title: CatalogTitle | None = None, *,
    detection: EpisodeNumberDetection | None = None, use_current_title: bool = True,
) -> str:
    """Manual video authority > specific filename/raw evidence > container."""
    manual = (video.content_type_manual or "").strip().casefold()
    if manual:
        return manual
    detection = detection or detect_episode_number(video.filename)
    if detection.supplementary_type:
        return normalize_supplementary_subtype(detection.supplementary_type)
    raw = normalize_supplementary_subtype(video.file_type or "other")
    if raw not in {"episode", "other"}:
        return raw
    if title is None and use_current_title:
        title = video.catalog_title
    if title is not None and title.effective_part_type in SUPPLEMENTARY_PART_TYPES:
        return title.effective_part_type
    if raw == "other" and (
        detection.is_standard or video.season_episode_number is not None
    ):
        # Other is also the scanner's unresolved fallback. A safe standard
        # filename in a main container already has episode semantics.
        return "episode"
    return raw


def is_film_video(video: Video) -> bool:
    """Use the shared effective classification for statistics and filters."""
    return effective_video_content_type(video) == "film"


def is_media_completion_video(
    video: Video,
    *,
    known_videos: Mapping[int, Video] | None = None,
) -> bool:
    """Only a currently VALID duplicate copy is not a completion unit."""
    # Local import avoids the catalog <-> numbering import cycle.
    from .numbering import collapses_into_duplicate_primary

    return not collapses_into_duplicate_primary(video, known_videos=known_videos)


def video_matches_filter(
    video: Video, filter_name: str, *,
    unresolved_duplicate_ids: set[int] | None = None,
    status: TranslationStatus | None = None,
) -> bool:
    status = status or translation_status(video)
    if filter_name in {"only-cs", "only-sk", "both", "missing", "unknown"}:
        if not is_media_completion_video(video):
            return False
    predicates = {
        "all": True,
        "only-cs": status.has_cs and not status.has_sk,
        "only-sk": status.has_sk and not status.has_cs,
        "both": status.has_cs and status.has_sk,
        "missing": not status.has_cs_or_sk,
        "unknown": status.has_unknown,
        "episodes": video.file_type == "episode",
        "films": filter_name == "films" and is_film_video(video),
        "bonus": video.file_type != "episode",
        "unassigned": video.catalog_title_id is None,
        "hierarchy-conflict": bool(
            video.catalog_collection
            and video.catalog_collection.hierarchy_status == "conflict"
        ),
        "hierarchy-review": bool(
            video.catalog_collection
            and (
                video.catalog_collection.hierarchy_status == "review_required"
                or video.season_episode_number is None
            )
        ),
        "all-duplicates": bool(
            video.duplicate_of_video_id is not None
            or video.id is not None
            and video.id in (unresolved_duplicate_ids or set())
        ),
        "manual-duplicate-suspected": video.duplicate_status_manual == "suspected",
    }
    if filter_name.startswith("type-"):
        return video.file_type == filter_name.removeprefix("type-")
    if filter_name not in predicates:
        raise ValueError(f"Neznámý filtr: {filter_name}")
    return predicates[filter_name]


def group_videos_by_series(
    videos: Iterable[Video], filter_name: str
) -> list[SeriesSummary]:
    return build_catalog_results(videos, filter_name).groups


def normalize_search_query(query: str | None) -> str:
    return (query or "").strip()[:200]


def natural_sort_key(value: str):
    normalized = unicodedata.normalize("NFKD", value.casefold())
    normalized = "".join(character for character in normalized if not unicodedata.combining(character))
    return tuple(int(part) if part.isdigit() else part for part in re.split(r"(\d+)", normalized))


GROUP_SORT_FIELDS = {
    "metadata": lambda group: group.metadata_ok,
    "title": lambda group: natural_sort_key(group.name),
    "total": lambda group: group.total,
    "episodes": lambda group: group.episodes,
    "variants": lambda group: group.variants,
    "bonus": lambda group: group.bonus,
    "cs": lambda group: group.cs,
    "sk": lambda group: group.sk,
    "missing": lambda group: group.missing,
    "unknown": lambda group: group.unknown,
    "matched": lambda group: group.matched,
    "translated": lambda group: group.translated,
}


def normalize_group_sort(sort: str | None, direction: str | None, query: str) -> tuple[str, str]:
    if sort not in GROUP_SORT_FIELDS:
        return ("relevance", "asc") if query else ("matched", "desc")
    return sort, direction if direction in {"asc", "desc"} else "asc"


def _contains_query(value: str | None, query: str) -> bool:
    return query in (value or "").casefold()


def video_matches_search(
    video: Video, query: str,
    *, detection: EpisodeNumberDetection | None = None,
    external_subtitle_paths: Iterable[str] | None = None,
) -> bool:
    if not query:
        return True
    season = derive_season_info(video.relative_path)
    detection = detection or detect_episode_number(video.filename)
    episode = detection.number if detection.is_standard else None
    canonical_episode = video.season_episode_number
    variant_group = video.__dict__.get("video_variant_group")
    values = (
        video.filename,
        video.relative_path,
        video.file_type,
        season.label,
        season.original,
        str(episode) if episode is not None else None,
        str(canonical_episode) if canonical_episode is not None else None,
        f"e{canonical_episode}" if canonical_episode is not None else None,
        f"e{canonical_episode:02d}" if canonical_episode is not None else None,
        variant_group.manual_label if variant_group is not None else None,
        variant_group.release_source if variant_group is not None else None,
        variant_group.content_variant if variant_group is not None else None,
        *(
            external_subtitle_paths
            if external_subtitle_paths is not None else (
                subtitle.relative_path
                for subtitle in effective_external_subtitles_for_video(video)
            )
        ),
    )
    return any(_contains_query(value, query) for value in values)


def build_catalog_results(
    videos: Iterable[Video], filter_name: str, query: str | None = None,
    sort: str | None = None, direction: str | None = None,
    title_name_preference: object = "romaji",
    *, request_index: CatalogRequestIndex | None = None,
) -> CatalogResults:
    video_list = list(videos)
    derived = request_index or build_catalog_request_index(video_list)
    unresolved_duplicate_ids = (
        unresolved_duplicate_video_ids(video_list)
        if filter_name == "all-duplicates" else None
    )
    query_text = normalize_search_query(query)
    folded_query = query_text.casefold()
    groups: dict[str, SeriesSummary] = {}
    all_by_title: dict[str, list[Video]] = {}
    initial_collection_names: dict[tuple[str, int], str] = {}
    for video in video_list:
        catalog_title = video.catalog_title
        collection = catalog_title.collection if catalog_title else video.catalog_collection
        root_collection = meaningful_root_collection(video)
        if root_collection is not None:
            collection = root_collection
            if catalog_title and catalog_title.collection is not root_collection:
                catalog_title = None
        identity = determine_parent_series(video.relative_path)
        is_unassigned_root = is_root_video(video) and root_collection is None
        group_path = (
            ROOT_FOLDER if is_unassigned_root
            else collection.relative_root_path if collection else identity.relative_path
        )
        if is_unassigned_root:
            group_name = ROOT_VIDEO_GROUP_LABEL
        elif collection is not None:
            collection_key = (
                ("id", collection.id)
                if collection.id is not None else ("object", id(collection))
            )
            group_name = initial_collection_names.get(collection_key)
            if group_name is None:
                group_name = catalog_collection_display_title(collection, titles=())
                initial_collection_names[collection_key] = group_name
        else:
            group_name = identity.name
        all_by_title.setdefault(group_path, []).append(video)
        summary = groups.setdefault(
            group_path,
            SeriesSummary(
                name=group_name, relative_path=group_path,
                catalog_title_id=video.catalog_title_id,
                catalog_collection_id=(collection.id if collection else None)
                if not is_unassigned_root else None,
                metadata_status=catalog_title.metadata_status if catalog_title else "unlinked",
                is_root_group=is_unassigned_root,
            ),
        )
        if catalog_title:
            summary.part_ids.add(catalog_title.id)
        summary.total += 1
        status = derived.translation_statuses.get(video) or translation_status(video)
        filter_match = video_matches_filter(
            video, filter_name,
            unresolved_duplicate_ids=unresolved_duplicate_ids,
            status=status,
        )
        summary.problematic += filter_match
        summary.episodes += video.file_type == "episode"
        summary.bonus += video.file_type != "episode"
        if is_media_completion_video(video):
            summary.cs += status.has_cs
            summary.sk += status.has_sk
            summary.missing += not status.has_cs_or_sk
            summary.unknown += status.has_unknown
            summary.translated_count += status.has_cs_or_sk
    # The public logical catalog counts canonical identities per CatalogTitle.
    # Filesystem/root rows without a safe title retain their physical fallback;
    # global inventory statistics are built elsewhere and remain unchanged.
    from .numbering import summarize_title_numbering
    from .metadata.completion import collection_metadata_ok, resolve_metadata_completion

    for title_path, title_videos_list in all_by_title.items():
        summary = groups[title_path]
        summary.episodes = 0
        summary.variants = 0
        videos_by_catalog_title: dict[tuple[str, int], list[Video]] = {}
        titles_by_key: dict[tuple[str, int], CatalogTitle] = {}
        unscoped_videos = []
        for video in title_videos_list:
            title = video.catalog_title
            if title is None:
                unscoped_videos.append(video)
                continue
            key = ("id", title.id) if title.id is not None else ("object", id(title))
            titles_by_key[key] = title
            videos_by_catalog_title.setdefault(key, []).append(video)
        completions = []
        for key, scoped_videos in videos_by_catalog_title.items():
            completion = resolve_metadata_completion(titles_by_key[key], scoped_videos)
            completions.append(completion)
            if completion.state == "confirmed":
                summary.linked_part_ids.add(titles_by_key[key].id)
            numbering = summarize_title_numbering(
                scoped_videos, titles_by_key[key], detections=derived.detections,
            )
            summary.episodes += numbering.logical_episode_count
            summary.variants += numbering.confirmed_variant_instance_count
        summary.metadata_ok = collection_metadata_ok(completions)
        summary.episodes += sum(
            video.file_type == "episode" for video in unscoped_videos
        )
    matches_by_title: dict[str, list[Video]] = {}
    for title_path, title_videos_list in all_by_title.items():
        first_title = title_videos_list[0].catalog_title
        first_collection = (
            first_title.collection if first_title else title_videos_list[0].catalog_collection
        )
        root_collection = meaningful_root_collection(title_videos_list[0])
        if root_collection is not None:
            first_collection = root_collection
        identity = determine_parent_series(title_videos_list[0].relative_path)
        is_unassigned_root = is_root_video(title_videos_list[0]) and root_collection is None
        display_name = (
            ROOT_VIDEO_GROUP_LABEL if is_unassigned_root
            else catalog_collection_display_title(
                first_collection,
                title_name_preference,
                titles=(
                    video.catalog_title
                    for video in title_videos_list
                    if video.catalog_title is not None
                ),
            )
            if first_collection else identity.name
        )
        groups[title_path].name = display_name
        display_path = (
            ROOT_FOLDER if is_unassigned_root
            else first_collection.relative_root_path if first_collection else identity.relative_path
        )
        filtered = [
            video for video in title_videos_list
            if video_matches_filter(
                video, filter_name,
                unresolved_duplicate_ids=unresolved_duplicate_ids,
                status=(
                    derived.translation_statuses.get(video)
                    or translation_status(video)
                ),
            )
        ]
        title_matches = bool(folded_query) and (
            _contains_query(display_name, folded_query)
            or _contains_query(display_path, folded_query)
            or any(
                _contains_query(video.catalog_title.local_title, folded_query)
                for video in title_videos_list if video.catalog_title
            )
        )
        matched_videos = filtered if not folded_query or title_matches else [
            video for video in filtered
            if video_matches_search(
                video, folded_query, detection=derived.detections.get(video),
                external_subtitle_paths=derived.external_subtitle_paths.get(video),
            )
        ]
        if matched_videos:
            matches_by_title[title_path] = sorted(
                matched_videos,
                key=lambda video: video_sort_key(
                    video, detection=derived.detections.get(video),
                ),
            )
            groups[title_path].matched = len(matched_videos)

    normalized_sort, normalized_direction = normalize_group_sort(sort, direction, query_text)
    selected_groups = [groups[path] for path in matches_by_title]
    if normalized_sort == "relevance":
        def relevance(summary: SeriesSummary):
            name = summary.name.casefold()
            if name == folded_query:
                rank = 0
            elif name.startswith(folded_query):
                rank = 1
            elif folded_query in name:
                rank = 2
            else:
                rank = 3
            return rank, natural_sort_key(summary.name)
        ordered_groups = sorted(selected_groups, key=relevance)
    else:
        field = GROUP_SORT_FIELDS[normalized_sort]
        if normalized_sort == "title":
            ordered_groups = sorted(
                selected_groups, key=field, reverse=normalized_direction == "desc"
            )
        else:
            ordered_groups = sorted(selected_groups, key=lambda summary: natural_sort_key(summary.name))
            ordered_groups = sorted(
                ordered_groups, key=field, reverse=normalized_direction == "desc"
            )
    return CatalogResults(
        ordered_groups, matches_by_title, query_text, normalized_sort, normalized_direction
    )


@dataclass(frozen=True)
class SeasonInfo:
    label: str | None
    original: str | None


SEASON_NUMBER = re.compile(
    r"^(?:s[ée]rie|series|season)\s*[-_. ]*0*(\d+)(?:\s*\([^)]*\))?$",
    re.IGNORECASE,
)
SHORT_SEASON = re.compile(r"^s\s*[-_. ]*0*(\d+)(?:\s*\([^)]*\))?$", re.IGNORECASE)
COUR_PART = re.compile(r"^(cour|part)\s*[-_. ]*0*(\d+)(?:\s*\([^)]*\))?$", re.IGNORECASE)


def derive_season_info(relative_path: str) -> SeasonInfo:
    for directory in PurePosixPath(relative_path).parts[:-1]:
        if match := SEASON_NUMBER.fullmatch(directory.strip()):
            return SeasonInfo(f"S{int(match.group(1))}", directory)
        if match := SHORT_SEASON.fullmatch(directory.strip()):
            return SeasonInfo(f"S{int(match.group(1))}", directory)
        if match := COUR_PART.fullmatch(directory.strip()):
            return SeasonInfo(f"{match.group(1).title()} {int(match.group(2))}", directory)
        if directory.strip().casefold() in {"special", "specials"}:
            return SeasonInfo("Specials", directory)
        if directory.strip().casefold() in {"ova", "oad"}:
            return SeasonInfo("OVA", directory)
    return SeasonInfo(None, None)


EXPLICIT_EPISODE = re.compile(
    r"(?:^|[^a-z0-9])(?:episode|ep|e)\s*[-_. ]*0*(\d{1,3})(?:v\d+)?(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)
SXXEXX_TOKEN = re.compile(
    r"(?<![a-z0-9])s0*(?P<season>\d{1,3})[\s._-]*"
    r"e0*(?P<episode>\d{1,3})(?!\.\d)(?:v\d+)?(?=$|[^a-z0-9])",
    re.IGNORECASE,
)
SXXEXX_FRACTIONAL_TOKEN = re.compile(
    r"(?<![a-z0-9])s0*(?P<season>\d{1,3})[\s._-]*"
    r"e0*(?P<episode>\d{1,3})\.(?P<fraction>\d+)"
    r"(?:v\d+)?(?=$|[^a-z0-9])",
    re.IGNORECASE,
)
SXXEXX_BRACKETED_SUPPLEMENTARY = re.compile(
    r"(?<![a-z0-9])s0*(?P<season>\d{1,3})[\s._-]*"
    r"e0*(?P<episode>\d{1,3})(?:v\d+)?[\s._-]*"
    r"\[\s*(?P<type>SP)\s*\](?P<title>.*)$",
    re.IGNORECASE,
)
TRAILING_EPISODE = re.compile(r"\s+-\s+0*(\d{1,3})(?:v\d+)?$", re.IGNORECASE)
TRAILING_PLAIN_EPISODE = re.compile(r"\s+0*(\d{1,3})(?:v\d+)?$", re.IGNORECASE)
TRAILING_EPISODE_WITH_TITLE = re.compile(
    r"^(?P<title>.+?)\s+-\s+(?P<episode>\d{2})"
    r"\s+-\s+(?P<episode_title>\S(?:.*\S)?)$",
    re.IGNORECASE,
)
TRAILING_EPISODE_WITH_VERSION_HINT = re.compile(
    r"^(?P<title>.+?)\s+-\s+(?P<episode>\d{2})\s+"
    r"(?P<version>\(?UC\)?|Ver\.TV|CZ(?:\s+END)?)$",
    re.IGNORECASE,
)
TRAILING_EPISODE_WITH_STRUCTURAL_MARKER = re.compile(
    r"^(?P<title>.+?)\s+-\s+(?P<episode>\d{2})(?P<marker>[AB])$",
    re.IGNORECASE,
)
ATTACHED_BANG_EPISODE = re.compile(
    r"^(?P<title>.{2,})!(?P<episode>\d{2})(?:v\d+)?$",
    re.IGNORECASE,
)
SUPPLEMENTARY_SEQUENCE = re.compile(
    r"(?:^|[^a-z0-9])"
    r"(?P<type>NCOP|NCED|OVA|OAD|SPECIALS?|OP|ED|PREVIEWS?|PV|RECAPS?|"
    r"BONUS(?:ES)?|EXTRAS?|CM|MENU)"
    r"\s*(?:(?:P|EPISODE|EP|E)\s*)?0*(?P<number>\d{1,3})(?:v\d+)?$",
    re.IGNORECASE,
)
SUPPLEMENTARY_MEDIA_PART_SEQUENCE = re.compile(
    r"(?:^|[^a-z0-9])(?P<type>NCOP|NCED|OVA|OAD|SPECIAL|OP|ED|PREVIEW|PV|CM)"
    r"\s*0*(?P<number>\d{1,3})\s+(?:MEDIA\s+)?PART\s+[1-9]\d*"
    r"(?:\s*(?:/|OF)\s*[1-9]\d*)?$", re.IGNORECASE,
)
BRACKETED_SUPPLEMENTARY_SEQUENCE = re.compile(
    r"\[\s*(?P<type>NCOP|NCED|OP|ED|CM|PV|MENU)\s*"
    r"0*(?P<number>\d{1,3})\s*\]",
    re.IGNORECASE,
)
OPENING_ENDING_TV_SEQUENCE = re.compile(
    r"(?:^|[^a-z0-9])(?P<type>NCOP|NCED|OP|ED)\s+Ver\.TV"
    r"(?P<number>0?[1-9]|[1-9]\d)$", re.IGNORECASE,
)
PARENTHESIZED_PV_SEQUENCE = re.compile(
    r"\(\s*(?P<type>PV)\s*0*(?P<number>\d{1,3})\s*\)", re.IGNORECASE,
)
LEGACY_BD_SPECIAL_SEQUENCE = re.compile(
    r"_bd_(?P<type>spec)_(?P<number>\d{2})$", re.IGNORECASE,
)
OPENING_ENDING_LETTER_SEQUENCE = re.compile(
    r"(?:^|[^a-z0-9])(?P<type>NCOP|NCED|OP|ED)\s*"
    r"(?P<number>\d{2})(?P<marker>[AB])$", re.IGNORECASE,
)
# The marker directly owns the number in ``OVA - 03`` and ``OVA Episode 03``.
# NCOP/NCED keep their unnumbered marker precedence; Extra stays outside,
# because the classifier treats it as Other rather than as a typed marker.
HYPHENATED_SUPPLEMENTARY_SEQUENCE = re.compile(
    r"(?:^|[^a-z0-9])(?P<type>OVA|OAD|SPECIALS?|OP|ED|PREVIEWS?|PV|RECAPS?|"
    r"BONUS(?:ES)?|CM|MENU)\s+-\s+0*(?P<number>\d{1,3})(?:v\d+)?$",
    re.IGNORECASE,
)
EPISODE_SUPPLEMENTARY_SEQUENCE = re.compile(
    r"(?:^|[^a-z0-9])(?P<type>OVA|OAD|SPECIALS?|OP|ED|PREVIEWS?|PV|RECAPS?|"
    r"BONUS(?:ES)?|CM|MENU)\s+EPISODE\s*0*(?P<number>\d{1,3})(?:v\d+)?"
    r"(?=$|[^a-z0-9.])",
    re.IGNORECASE,
)
BRACKETED_UNNUMBERED_SUPPLEMENTARY_MARKER = re.compile(
    r"\[\s*(?P<type>NCOP|NCED|OP|ED|CM|PV|MENU)\s*\]",
    re.IGNORECASE,
)
UNNUMBERED_SUPPLEMENTARY_SUFFIX = re.compile(
    r"(?:^|[^a-z0-9])"
    r"(?P<type>NCOP|NCED|OVA|OAD|SPECIALS?|OP|ED|PREVIEWS?|PV|RECAPS?|"
    r"BONUS(?:ES)?|EXTRAS?|CM|MENU)\s*$",
    re.IGNORECASE,
)
GROUPED_CREDITLESS_CLEAN_MARKER = re.compile(
    r"[\[(]\s*(?:CREDITLESS|CLEAN)\s+"
    r"(?P<type>OPENING|OP|ENDING|ED)\s*[\])]",
    re.IGNORECASE,
)
TRAILING_CREDITLESS_CLEAN_MARKER = re.compile(
    r"(?:^|\s+-\s+)(?:CREDITLESS|CLEAN)\s+"
    r"(?P<type>OPENING|OP|ENDING|ED)\s*$",
    re.IGNORECASE,
)
CM_COLLECTION_MARKER = re.compile(
    r"[\[(]\s*CM\s+COLLECTION\s*[\])]",
    re.IGNORECASE,
)
STANDALONE_OP_ED_MARKER = re.compile(r"^(?P<type>OP|ED)$", re.IGNORECASE)
EXPLICIT_NCOP_NCED_MARKER = re.compile(
    r"(?<![a-z0-9])(?P<type>NCOP|NCED)(?![a-z0-9])",
    re.IGNORECASE,
)
SUPPLEMENTARY_CONTEXT_SUFFIX = re.compile(
    r"(?:^|[^a-z0-9])(?:NCOP|NCED|OVA|OAD|SPECIALS?|OP|ED|PREVIEWS?|PV|"
    r"RECAPS?|BONUS(?:ES)?|EXTRAS?|SHORTS?|TRAILERS?|CM|COMMERCIAL|MENU)\s*$",
    re.IGNORECASE,
)
BARE_EPISODE = re.compile(r"0\d{1,2}(?:v\d+)?", re.IGNORECASE)
EXPLICIT_FRACTIONAL_EPISODE = re.compile(
    r"(?:^|[^a-z0-9])(?:episode|ep|e)\s*[-_. ]*0*(\d{1,3})\.(\d+)"
    r"(?:v\d+)?(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)
TRAILING_FRACTIONAL_EPISODE = re.compile(
    r"(?:\s+-\s+|\s+)0*(\d{1,3})\.(\d+)(?:v\d+)?$", re.IGNORECASE
)
DISPLAY_TITLE_EPISODE_SUFFIX = re.compile(
    r"(?P<title>.+?)(?:\s+-\s+|\s+)"
    r"(?:(?:episode|ep|e)\s*[-_. ]*)?"
    r"(?:0*\d{1,3}(?:\.\d+)?)(?:v\d+)?$",
    re.IGNORECASE,
)
DISPLAY_TITLE_OVA_PART_SUFFIX = re.compile(
    r"(?P<title>.+?)(?:\s+-\s+|\s+)OVA\s+P0*\d{1,3}(?:v\d+)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class EpisodeNumberDetection:
    kind: str
    number: int | None = None
    fraction: str | None = None
    supplementary_type: str | None = None
    context_hint: str | None = None
    season_hint: int | None = None
    filename_episode_hint: int | None = None
    title_candidate: str | None = None
    version_hint: str | None = None
    structural_marker: str | None = None

    @property
    def is_standard(self) -> bool:
        return self.kind == "standard"

    @property
    def is_nonstandard(self) -> bool:
        return self.kind in {"zero", "fractional", "structural_variant"}

    @property
    def is_supplementary(self) -> bool:
        return self.kind == "supplementary"

    @property
    def supplementary_number(self) -> int | None:
        return self.number if self.is_supplementary else None

    @property
    def sortable_episode_value(self) -> Decimal | None:
        """Return an exact filename position without making it canonical."""
        if self.kind == "standard" and self.number is not None:
            return Decimal(self.number)
        if self.kind == "fractional" and self.number is not None and self.fraction:
            return Decimal(f"{self.number}.{self.fraction}")
        return None

    @property
    def display_value(self) -> str | None:
        if self.kind == "zero":
            return "00"
        if self.kind == "fractional" and self.number is not None and self.fraction:
            return f"{self.number}.{self.fraction}"
        if (
            self.kind == "structural_variant"
            and self.number is not None
            and self.structural_marker
        ):
            return f"{self.number}{self.structural_marker}"
        if self.kind == "standard" and self.number is not None:
            return str(self.number)
        if self.is_supplementary and self.number is not None:
            label = {
                "ova": "OVA", "special": "Special", "ncop": "NCOP", "nced": "NCED",
                "op": "OP", "ed": "ED", "preview": "Preview", "recap": "Recap",
                "bonus": "Bonus", "cm": "CM", "menu": "Menu",
            }.get(self.supplementary_type or "", "Doplněk")
            return f"{label} {self.number:02d}"
        return None


def _has_supplementary_context(title: str) -> bool:
    """Do not let new episode suffixes override an explicit content marker."""
    return SUPPLEMENTARY_CONTEXT_SUFFIX.search(title.rstrip(" -_.")) is not None


def _normalized_version_hint(raw: str) -> str:
    normalized = " ".join(raw.strip().split()).casefold()
    if normalized.strip("()") == "uc":
        return "UC"
    if normalized == "ver.tv":
        return "Ver.TV"
    return "CZ END" if normalized == "cz end" else "CZ"


def _exact_supplementary_detection(stem: str) -> EpisodeNumberDetection | None:
    if match := SUPPLEMENTARY_MEDIA_PART_SEQUENCE.search(stem):
        return EpisodeNumberDetection(
            "supplementary", int(match.group("number")),
            supplementary_type=normalize_supplementary_subtype(match.group("type")),
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
        )
    if match := BRACKETED_SUPPLEMENTARY_SEQUENCE.search(stem):
        return EpisodeNumberDetection(
            "supplementary",
            int(match.group("number")),
            supplementary_type=normalize_supplementary_subtype(match.group("type")),
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
        )
    # Audited explicit suffixes: the adjacent type owns the number. Release
    # metadata is not searched for digits, and A/B remains only raw evidence.
    for pattern in (
        OPENING_ENDING_TV_SEQUENCE, PARENTHESIZED_PV_SEQUENCE,
        LEGACY_BD_SPECIAL_SEQUENCE, OPENING_ENDING_LETTER_SEQUENCE,
        HYPHENATED_SUPPLEMENTARY_SEQUENCE, EPISODE_SUPPLEMENTARY_SEQUENCE,
    ):
        if match := pattern.search(stem):
            raw_type = match.group("type").casefold()
            return EpisodeNumberDetection(
                "supplementary", int(match.group("number")),
                supplementary_type=(
                    "special" if raw_type == "spec"
                    else normalize_supplementary_subtype(raw_type)
                ),
                context_hint=stem[:match.start()].rstrip(" -_.") or None,
                version_hint="Ver.TV" if pattern is OPENING_ENDING_TV_SEQUENCE else None,
                structural_marker=(match.groupdict().get("marker") or "").upper() or None,
            )
    if match := BRACKETED_UNNUMBERED_SUPPLEMENTARY_MARKER.search(stem):
        return EpisodeNumberDetection(
            "supplementary",
            supplementary_type=normalize_supplementary_subtype(match.group("type")),
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
        )
    for pattern in (
        GROUPED_CREDITLESS_CLEAN_MARKER,
        TRAILING_CREDITLESS_CLEAN_MARKER,
    ):
        if match := pattern.search(stem):
            raw_type = match.group("type").casefold()
            subtype = "ncop" if raw_type in {"opening", "op"} else "nced"
            return EpisodeNumberDetection(
                "supplementary",
                supplementary_type=subtype,
                context_hint=stem[:match.start()].rstrip(" -_.") or None,
            )
    if match := CM_COLLECTION_MARKER.search(stem):
        return EpisodeNumberDetection(
            "supplementary",
            supplementary_type="cm",
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
        )
    if match := STANDALONE_OP_ED_MARKER.fullmatch(stem):
        return EpisodeNumberDetection(
            "supplementary",
            supplementary_type=match.group("type").casefold(),
        )
    if (
        (match := EXPLICIT_NCOP_NCED_MARKER.search(stem))
        and SUPPLEMENTARY_SEQUENCE.search(stem) is None
    ):
        return EpisodeNumberDetection(
            "supplementary",
            supplementary_type=match.group("type").casefold(),
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
        )
    if match := UNNUMBERED_SUPPLEMENTARY_SUFFIX.search(stem):
        return EpisodeNumberDetection(
            "supplementary",
            supplementary_type=normalize_supplementary_subtype(match.group("type")),
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
        )
    return None


_episode_detections: ContextVar[dict[str, EpisodeNumberDetection] | None] = ContextVar(
    "episode_detections", default=None,
)


@contextmanager
def reuse_episode_detections() -> Iterator[None]:
    """Share raw filename evidence for a single homepage request."""
    token = _episode_detections.set({})
    try:
        yield
    finally:
        _episode_detections.reset(token)


def detect_episode_number(filename: str) -> EpisodeNumberDetection:
    """Bezpečně rozliší standardní, variantní a další nekanonické číslování."""
    detections = _episode_detections.get()
    if detections is None:
        return _detect_episode_number(filename)
    detection = detections.get(filename)
    if detection is None:
        detection = _detect_episode_number(filename)
        detections[filename] = detection
    return detection


def _detect_episode_number(filename: str) -> EpisodeNumberDetection:
    stem = PurePosixPath(filename).stem
    if match := SXXEXX_BRACKETED_SUPPLEMENTARY.search(stem):
        title_candidate = match.group("title").lstrip(" -_.").strip() or None
        return EpisodeNumberDetection(
            "supplementary",
            supplementary_type="special",
            context_hint=stem[:match.start()].rstrip(" -_.") or None,
            season_hint=int(match.group("season")),
            filename_episode_hint=int(match.group("episode")),
            title_candidate=title_candidate,
        )
    if exact_supplementary := _exact_supplementary_detection(stem):
        return exact_supplementary
    if match := SUPPLEMENTARY_SEQUENCE.search(stem):
        number = int(match.group("number"))
        supplementary_type = normalize_supplementary_subtype(match.group("type"))
        context_hint = stem[:match.start()].rstrip(" -_.") or None
        return EpisodeNumberDetection(
            "supplementary", number, supplementary_type=supplementary_type,
            context_hint=context_hint,
        )
    if match := SXXEXX_FRACTIONAL_TOKEN.search(stem):
        number = int(match.group("episode"))
        title_candidate = stem[match.end():].lstrip(" -_.").strip() or None
        return EpisodeNumberDetection(
            "fractional",
            number,
            match.group("fraction"),
            season_hint=int(match.group("season")),
            filename_episode_hint=number,
            title_candidate=title_candidate,
        )
    if match := SXXEXX_TOKEN.search(stem):
        number = int(match.group("episode"))
        title_candidate = stem[match.end():].lstrip(" -_.").strip() or None
        return EpisodeNumberDetection(
            "zero" if number == 0 else "standard",
            number,
            season_hint=int(match.group("season")),
            filename_episode_hint=number,
            title_candidate=title_candidate,
        )
    for pattern in (EXPLICIT_FRACTIONAL_EPISODE, TRAILING_FRACTIONAL_EPISODE):
        if match := pattern.search(stem):
            return EpisodeNumberDetection(
                "fractional", int(match.group(1)), match.group(2)
            )
    if match := TRAILING_EPISODE_WITH_STRUCTURAL_MARKER.fullmatch(stem):
        if not _has_supplementary_context(match.group("title")):
            return EpisodeNumberDetection(
                "structural_variant",
                int(match.group("episode")),
                filename_episode_hint=int(match.group("episode")),
                structural_marker=match.group("marker").upper(),
            )
    if match := TRAILING_EPISODE_WITH_VERSION_HINT.fullmatch(stem):
        if not _has_supplementary_context(match.group("title")):
            number = int(match.group("episode"))
            return EpisodeNumberDetection(
                "zero" if number == 0 else "standard",
                number,
                version_hint=_normalized_version_hint(match.group("version")),
            )
    if match := TRAILING_EPISODE_WITH_TITLE.fullmatch(stem):
        if not _has_supplementary_context(match.group("title")):
            number = int(match.group("episode"))
            return EpisodeNumberDetection(
                "zero" if number == 0 else "standard",
                number,
                title_candidate=match.group("episode_title"),
            )
    if match := ATTACHED_BANG_EPISODE.fullmatch(stem):
        if not _has_supplementary_context(match.group("title")):
            number = int(match.group("episode"))
            return EpisodeNumberDetection("zero" if number == 0 else "standard", number)
    for pattern in (EXPLICIT_EPISODE, TRAILING_EPISODE, TRAILING_PLAIN_EPISODE):
        if match := pattern.search(stem):
            number = int(match.group(1))
            return EpisodeNumberDetection("zero" if number == 0 else "standard", number)
    if BARE_EPISODE.fullmatch(stem):
        number = int(re.match(r"0*(\d+)", stem, re.IGNORECASE).group(1))
        return EpisodeNumberDetection("zero" if number == 0 else "standard", number)
    return EpisodeNumberDetection("unknown")


@dataclass(frozen=True)
class VideoContentDisplay:
    """Prezentační effective klasifikace a nekanonická pozice videa."""

    value: str
    label: str
    is_manual: bool
    display_label: str
    noncanonical_position: str | None
    supplementary_label: str | None = None
    supplementary_type_label: str | None = None
    supplementary_ordinal: int | None = None


def effective_video_content_display(video: Video) -> VideoContentDisplay:
    """Vrátí read-model klasifikace bez zápisu do numbering nebo DB.

    Ruční video-level klasifikace používá společnou effective content autoritu.
    Desetinné/nestandardní označení se znovu bezpečně čte z filename a
    slouží jen jako lokální prezentační pozice; nikdy se nepřevádí do
    integer canonical episode polí.
    """
    manual_value = (video.content_type_manual or "").strip().casefold()
    is_manual = bool(manual_value)
    detection = detect_episode_number(video.filename)
    value = effective_video_content_type(video, detection=detection)
    label = VIDEO_CONTENT_TYPE_LABELS.get(value, value)
    # Local import avoids the catalog -> numbering -> catalog module cycle.
    from .numbering import format_episode_position, effective_recap_episode_number
    from .supplementary import supplementary_ordinal

    ordinal = supplementary_ordinal(video, detection=detection)
    if ordinal is not None:
        label = ordinal.display_label

    recap_position = effective_recap_episode_number(video, detection=detection)
    noncanonical_position = (
        format_episode_position(recap_position)
        if value == "recap" and recap_position is not None
        else detection.display_value if detection.is_nonstandard else None
    )
    return VideoContentDisplay(
        value=value,
        label=label,
        is_manual=is_manual,
        display_label=(f"{label} · ručně zařazeno" if is_manual else label),
        noncanonical_position=noncanonical_position,
        supplementary_label=(
            ordinal.display_label
            if ordinal is not None and (ordinal.number is not None or not detection.is_nonstandard)
            else None
        ),
        supplementary_type_label=ordinal.type_label if ordinal is not None else None,
        supplementary_ordinal=ordinal.number if ordinal is not None else None,
    )


def catalog_video_identity(video: Video, title: CatalogTitle) -> str:
    """Compact effective hierarchy identity without inventing an episode."""
    content = effective_video_content_display(video)
    if content.supplementary_label:
        return content.supplementary_label
    if content.noncanonical_position:
        return str(content.noncanonical_position)
    if content.value != "episode":
        return content.label
    if video.season_episode_number is not None:
        if title.effective_season_number is not None:
            return (
                f"S{title.effective_season_number:02d}"
                f"E{video.season_episode_number:02d}"
            )
        return f"E{video.season_episode_number:02d}"
    return catalog_title_series_label(title)


def derive_episode_number(filename: str) -> int | None:
    detection = detect_episode_number(filename)
    return detection.number if detection.is_standard else None


TYPE_ORDER = {
    "episode": 0, "special": 1, "ova": 2, "ncop": 3, "nced": 4,
    "op": 5, "ed": 6, "recap": 7, "pv": 8, "bonus": 9,
    "cm": 10, "menu": 11, "other": 12,
}


def video_sort_key(
    video: Video, *, detection: EpisodeNumberDetection | None = None,
):
    season = derive_season_info(video.relative_path).label
    if season and (match := re.fullmatch(r"S(\d+)", season)):
        season_key = (0, int(match.group(1)), "")
    elif season is None:
        season_key = (1, 0, "")
    else:
        season_key = (2, 0, season.casefold())
    detection = detection or detect_episode_number(video.filename)
    # Manual Recap authority and canonical numbering must drive presentation
    # before filename evidence.  The resolver returns Decimal, never a string.
    from .numbering import effective_video_sort_position

    episode = effective_video_sort_position(video, detection)
    filename_has_episode_position = episode is not None
    return (
        not filename_has_episode_position and video.file_type != "episode",
        season_key,
        episode is None,
        episode if episode is not None else Decimal(0),
        TYPE_ORDER.get(video.file_type, 99),
        current_physical_filename(video).casefold(),
    )


def title_videos(videos: Iterable[Video], title_path: str) -> list[Video]:
    return sorted(
        (video for video in videos if determine_parent_series(video.relative_path).relative_path == title_path),
        key=video_sort_key,
    )


VIDEO_SORT_FIELDS = {"season", "episode", "filename", "type", "resolution", "audio", "path"}


def normalize_video_sort(sort: str | None, direction: str | None) -> tuple[str, str]:
    if sort not in VIDEO_SORT_FIELDS:
        return "default", "asc"
    return sort, direction if direction in {"asc", "desc"} else "asc"


def sort_title_videos(
    videos: Iterable[Video], sort: str | None = None, direction: str | None = None,
    *, detections: Mapping[Video, EpisodeNumberDetection] | None = None,
) -> tuple[list[Video], str, str]:
    normalized_sort, normalized_direction = normalize_video_sort(sort, direction)
    values = list(videos)
    if normalized_sort == "default":
        return sorted(
            values,
            key=lambda video: video_sort_key(
                video,
                detection=detections.get(video) if detections is not None else None,
            ),
        ), normalized_sort, normalized_direction

    def field(video: Video):
        season = derive_season_info(video.relative_path).label or ""
        from .numbering import effective_video_sort_position

        episode = effective_video_sort_position(
            video,
            detections.get(video) if detections is not None else None,
        )
        fields = {
            "season": natural_sort_key(season),
            "episode": (episode is None, episode or Decimal(0)),
            "filename": natural_sort_key(current_physical_filename(video)),
            "type": (TYPE_ORDER.get(video.file_type, 99), natural_sort_key(video.file_type)),
            "resolution": (video.width or 0) * (video.height or 0),
            "audio": natural_sort_key(" ".join(
                f"{track.language} {track.codec or ''}" for track in video.audio_tracks
            )),
            "path": natural_sort_key(video.relative_path),
        }
        return fields[normalized_sort]

    return (
        sorted(values, key=field, reverse=normalized_direction == "desc"),
        normalized_sort,
        normalized_direction,
    )


def set_manual_hardsub(
    video: Video, mode: str, *, verified_at: datetime | None = None
) -> None:
    values = {
        "unknown": (False, False),
        "none": (False, False),
        "cs": (True, False),
        "sk": (False, True),
        "both": (True, True),
    }
    if mode not in values:
        raise ValueError("Neplatná hodnota ručního hardsubu")
    video.manual_hardsub_cs, video.manual_hardsub_sk = values[mode]
    video.manual_hardsub_verified_at = (
        None if mode == "unknown" else (verified_at or datetime.now(timezone.utc))
    )
