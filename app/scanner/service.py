from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING
from dataclasses import dataclass
from collections import defaultdict
import logging
import multiprocessing
import os
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from app.maintenance import maintenance_for, writer_admission

from app.catalog import (
    classify_video, is_root_video, meaningful_root_collection, normalize_language, normalize_title,
)
from app.title_identity import TitleLocatorIndex
from app.hierarchy import derive_library_hierarchy
from app.hierarchy_assignment import (
    preserved_membership_title,
    structural_placement_collection,
)
from app.hierarchy_authority import manual_hierarchy_snapshot_requires_preservation
from app.hierarchy_evaluation import finalize_collection_hierarchy
from app.external_subtitle_compatibility import (
    HUMAN_COMPATIBILITY_STATUSES,
    remove_automatic_matches,
    synchronize_automatic_match,
)
from app.hierarchy_review import (
    apply_collection_grouping_authority,
    collection_grouping_authority_targets,
    extract_local_period_hint,
)
from app.manual_split import (
    apply_manual_split_decisions,
    evaluate_persisted_manual_split,
    historical_manual_split_ambiguities,
    manual_split_rule_titles,
    manual_split_titles,
    persisted_manual_split_authority_collections,
)
from app.models import (
    AudioTrack, CatalogCollection, CatalogTitle, ExternalSubtitle, InternalSubtitle,
    UnresolvedExternalSubtitle, Video,
)
from app.numbering import recalculate_collection_numbering
from app.probe import ProbeError, probe_video
from app.subtitle_review import relative_path_rejected_video_ids, transfer_rejected_video_ids
from app.subtitles import SUBTITLE_EXTENSIONS, VOBSUB_EXTENSIONS, read_and_detect, safe_subtitle_matches
from app.video_variants import (
    assign_video_catalog_title,
    reconcile_video_catalog_title,
)
from app.target_planner import import_namespace
if TYPE_CHECKING:
    from app.target_execution_manifest import ExecutionManifest
    from app.target_execution_guard import NormalOperation

logger = logging.getLogger(__name__)
VIDEO_EXTENSIONS = {".mkv", ".mp4", ".m4v", ".avi"}
IGNORED_DIRECTORIES = {"#recycle", "@eadir"}
MAX_REMOVAL_PERCENT = 20


class LibrarySafetyError(RuntimeError):
    def __init__(self, message: str, *, confirmation_allowed: bool = False):
        super().__init__(message)
        self.confirmation_allowed = confirmation_allowed


class LibraryUnavailableError(LibrarySafetyError):
    def __init__(self, message: str, *, last_successful_file: str | None = None, result=None):
        super().__init__(message)
        self.last_successful_file = last_successful_file
        self.result = result


@dataclass
class ScanResult:
    found: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    errors: int = 0


def iter_videos(root: Path):
    def raise_walk_error(error: OSError) -> None:
        raise error

    for current, directories, files in os.walk(
        root, topdown=True, onerror=raise_walk_error, followlinks=False
    ):
        directories[:] = sorted(
            d for d in directories
            if d.casefold() not in IGNORED_DIRECTORIES and not d.startswith(".")
            and not import_namespace((Path(current) / d).relative_to(root).as_posix())
        )
        for filename in sorted(files):
            path = Path(current) / filename
            if path.suffix.lower() in VIDEO_EXTENSIONS:
                yield path


def iter_external_subtitles(root: Path):
    def raise_walk_error(error: OSError) -> None:
        raise error

    for current, directories, files in os.walk(
        root, topdown=True, onerror=raise_walk_error, followlinks=False
    ):
        directories[:] = sorted(
            d for d in directories
            if d.casefold() not in IGNORED_DIRECTORIES and not d.startswith(".")
            and not import_namespace((Path(current) / d).relative_to(root).as_posix())
        )
        vobsub = defaultdict(list)
        for filename in sorted(files):
            path = Path(current) / filename
            extension = path.suffix.lower()
            if extension in SUBTITLE_EXTENSIONS:
                yield path
            elif extension in VOBSUB_EXTENSIONS:
                vobsub[path.stem.casefold()].append(path)
        for pair in vobsub.values():
            if len(pair) == 2 and {p.suffix.lower() for p in pair} == VOBSUB_EXTENSIONS:
                yield from pair


def is_on_mounted_source(root: Path) -> bool:
    """Return true for a path at or below a mount other than the root filesystem."""
    current = root.resolve()
    while current != current.parent:
        if os.path.ismount(current):
            return True
        current = current.parent
    return False


def _library_healthcheck_worker(root: str, require_mount: bool, sender) -> None:
    try:
        path = Path(root)
        if not path.is_dir():
            raise OSError("kořen knihovny není dostupný adresář")
        if require_mount and not is_on_mounted_source(path):
            raise OSError("kořen knihovny už neleží na připojeném zdroji")
        with os.scandir(path) as entries:
            next(entries, None)
        sender.send((True, None))
    except BaseException as exc:
        try:
            sender.send((False, str(exc)))
        except (BrokenPipeError, OSError):
            pass
    finally:
        sender.close()


def check_library_access(root: Path, *, timeout_seconds: float = 10, require_mount: bool = False) -> None:
    receiver, sender = multiprocessing.Pipe(duplex=False)
    process = multiprocessing.Process(
        target=_library_healthcheck_worker,
        args=(str(root), require_mount, sender),
        daemon=True,
    )
    process.start()
    sender.close()
    process.join(max(0.1, float(timeout_seconds)))
    if process.is_alive():
        process.terminate()
        process.join(1)
        if process.is_alive():
            process.kill()
            process.join(1)
        receiver.close()
        raise LibraryUnavailableError(
            f"Kontrola přístupu ke knihovně překročila timeout {timeout_seconds:g} s."
        )
    try:
        try:
            ok, detail = receiver.recv() if receiver.poll() else (False, "kontrola přístupu selhala")
        except EOFError:
            ok, detail = False, "proces kontroly přístupu skončil bez výsledku"
    finally:
        receiver.close()
    if not ok:
        raise LibraryUnavailableError(f"Knihovna není dostupná: {detail}.")


def _root_folder(relative: Path) -> str:
    return relative.parts[0] if len(relative.parts) > 1 else "."


def _sync_external_subtitles(
    session: Session, library_root: Path, videos: list[Video], *, preserved_ids=frozenset(),
    preserve_known: bool = False,
) -> None:
    """Account for every physical subtitle once while preserving manual authority."""
    session.flush()
    video_by_relative = {video.relative_path: video for video in videos}
    videos_by_parent: dict[Path, list[Path]] = defaultdict(list)
    for relative_path in video_by_relative:
        absolute_path = library_root / relative_path
        videos_by_parent[absolute_path.parent].append(absolute_path)

    linked_by_path: dict[str, list[ExternalSubtitle]] = defaultdict(list)
    for subtitle in session.scalars(select(ExternalSubtitle).options(
        selectinload(ExternalSubtitle.compatibilities)
    )).all():
        linked_by_path[subtitle.relative_path].append(subtitle)
    unresolved_by_path = {
        subtitle.relative_path: subtitle
        for subtitle in session.scalars(select(UnresolvedExternalSubtitle)).all()
    }

    physical_paths = list(iter_external_subtitles(library_root))
    seen = {path.relative_to(library_root).as_posix() for path in physical_paths}
    for relative_path, rows in linked_by_path.items():
        if relative_path not in seen:
            if any(row.id in preserved_ids for row in rows):
                raise LibrarySafetyError('Reorganization requires review: known subtitle missing')
            for row in rows:
                session.delete(row)
    for relative_path, row in unresolved_by_path.items():
        if relative_path not in seen:
            session.delete(row)

    for path in physical_paths:
        relative_path = path.relative_to(library_root).as_posix()
        language = read_and_detect(path) if path.suffix.lower() in SUBTITLE_EXTENSIONS else "unknown"
        data = {
            "relative_path": relative_path,
            "filename": path.name,
            "extension": path.suffix.lower(),
            "codec": path.suffix.lower().lstrip("."),
            "language": language,
            "normalized_language": normalize_language(language),
        }
        linked = linked_by_path.get(relative_path, [])
        manual = [row for row in linked if row.match_method == "manual"]
        human_authority = [
            row
            for subtitle in linked
            for row in subtitle.compatibilities
            if row.status in HUMAN_COMPATIBILITY_STATUSES
        ]
        unresolved = unresolved_by_path.get(relative_path)

        # Execution already carries the explicit physical subtitle identity and
        # M:N compatibility. A new basename cannot revoke or invent that relation.
        if any(row.id in preserved_ids for row in linked):
            for row in linked:
                row.codec = data['codec']
                row.language = data['language']
                row.normalized_language = data['normalized_language']
            continue

        if manual:
            keep = min(manual, key=lambda row: row.id or 0)
            keep.codec = data["codec"]
            keep.language = data["language"]
            keep.normalized_language = data["normalized_language"]
            transfer_rejected_video_ids(
                [*([unresolved] if unresolved is not None else []), *linked], keep,
            )
            for row in linked:
                if row is not keep:
                    session.delete(row)
            if unresolved is not None:
                session.delete(unresolved)
            continue

        if unresolved is not None and unresolved.status == "confirmed_no_match":
            unresolved.extension = data["extension"]
            unresolved.language = data["language"]
            unresolved.normalized_language = data["normalized_language"]
            transfer_rejected_video_ids(linked, unresolved)
            for row in linked:
                session.delete(row)
            continue

        match_method, candidates = safe_subtitle_matches(
            videos_by_parent.get(path.parent, []), path,
        )
        safe_video = None
        if len(candidates) == 1:
            candidate_video = video_by_relative[
                candidates[0].relative_to(library_root).as_posix()
            ]
            # Candidate rejection is pair authority, not a property of the
            # currently-unresolved row: a past detour through a different
            # automatic or manual match may have carried it onto a linked
            # ExternalSubtitle instead. One canonical resolver decides.
            if candidate_video.id not in relative_path_rejected_video_ids(
                unresolved, linked,
            ):
                safe_video = candidate_video

        if safe_video is not None:
            video = safe_video
            keep = min(linked, key=lambda row: row.id or 0) if linked else None
            if keep is None:
                keep = ExternalSubtitle(relative_path=relative_path)
                session.add(keep)
            keep.codec = data["codec"]
            keep.language = data["language"]
            keep.normalized_language = data["normalized_language"]
            if keep.match_method != "manual":
                keep.match_method = "automatic"
            # Carry every other row's rejection memory onto the surviving one
            # before they are discarded, so a later detour cannot forget it.
            transfer_rejected_video_ids(
                [*([unresolved] if unresolved is not None else []), *linked], keep,
            )
            synchronize_automatic_match(session, keep, video)
            for row in linked:
                if row is not keep:
                    session.delete(row)
            if unresolved is not None:
                session.delete(unresolved)
            logger.debug(
                "Externí titulek %s bezpečně přiřazen (%s) k %s",
                relative_path, match_method, video.relative_path,
            )
            continue

        if linked and human_authority:
            keep = min(linked, key=lambda row: row.id or 0)
            keep.codec = data["codec"]
            keep.language = data["language"]
            keep.normalized_language = data["normalized_language"]
            transfer_rejected_video_ids(
                [*([unresolved] if unresolved is not None else []), *linked], keep,
            )
            remove_automatic_matches(session, keep)
            for row in linked:
                if row is not keep:
                    session.delete(row)
            if unresolved is not None:
                session.delete(unresolved)
            continue

        if preserve_known and any(row.compatibilities for row in linked):
            for row in linked:
                row.codec = data['codec']
                row.language = data['language']
                row.normalized_language = data['normalized_language']
            continue

        if unresolved is None:
            unresolved = UnresolvedExternalSubtitle(
                relative_path=relative_path,
                filename=data["filename"],
                extension=data["extension"],
            )
            session.add(unresolved)
        # The physical subtitle is falling back to unresolved: any rejection
        # recorded while it was linked (a past detour) must not be lost.
        transfer_rejected_video_ids(linked, unresolved)
        for row in linked:
            session.delete(row)
        unresolved.extension = data["extension"]
        unresolved.language = data["language"]
        unresolved.normalized_language = data["normalized_language"]
        unresolved.status = "unresolved"


def _sync_audio_tracks(
    session: Session, video: Video, track_data: list[dict]
) -> None:
    """Preserve manual authority while refreshing ffprobe data by stream index."""
    with session.no_autoflush:
        existing = {track.stream_index: track for track in video.audio_tracks}
        incoming = {int(track["stream_index"]): track for track in track_data}

        for stream_index, data in incoming.items():
            track = existing.get(stream_index)
            if track is None:
                video.audio_tracks.append(AudioTrack(**data))
            else:
                track.codec = data.get("codec")
                track.language = data.get("language") or "unknown"

        for stream_index, track in existing.items():
            if stream_index not in incoming:
                video.audio_tracks.remove(track)


def _sync_internal_subtitles(
    session: Session, video: Video, track_data: list[dict]
) -> None:
    """Refresh factual fields by stream index and preserve human language authority."""
    with session.no_autoflush:
        existing = {track.stream_index: track for track in video.internal_subtitles}
        incoming = {int(track["stream_index"]): track for track in track_data}

        for stream_index, data in incoming.items():
            normalized = normalize_language(data.get("language"), data.get("title"))
            track = existing.get(stream_index)
            if track is None:
                video.internal_subtitles.append(InternalSubtitle(
                    **data, normalized_language=normalized,
                ))
            else:
                track.codec = data.get("codec")
                track.language = data.get("language") or "unknown"
                track.normalized_language = normalized
                track.title = data.get("title")

        for stream_index, track in existing.items():
            if stream_index not in incoming:
                video.internal_subtitles.remove(track)


def _scan_library(
    session: Session,
    root: Path,
    *,
    require_mount: bool = False,
    confirm_deletions: bool = False,
    ffprobe_timeout_seconds: float = 60,
    library_access_timeout_seconds: float = 10,
    library_healthcheck_interval_files: int = 25,
    scanning_manifest: ExecutionManifest | None = None,
    normal_operation: NormalOperation | None = None,
) -> ScanResult:
    root = root.absolute()
    # Existing staging rows require an explicit decision. Hiding their files
    # from discovery must never turn into ordinary missing-file deletion.
    with session.no_autoflush:
        for model in (Video, ExternalSubtitle, UnresolvedExternalSubtitle):
            if any(import_namespace(path) for path in session.scalars(select(model.relative_path))):
                raise LibrarySafetyError('IMPORT catalog records require explicit review before scanning.')
    result = ScanResult()
    last_successful_file: str | None = None
    try:
        check_library_access(
            root, timeout_seconds=library_access_timeout_seconds, require_mount=require_mount
        )
    except LibraryUnavailableError as exc:
        exc.result = result
        raise
    existing = {v.relative_path: v for v in session.scalars(select(Video)).all()}
    preserved_video_ids = set()
    preserved_title_ids = set()
    preserved_subtitle_ids = set()
    preserved_unresolved_ids = set()
    if normal_operation:
        # Current paths identify existing rows. Canonical directory/basename
        # presentation must never become hierarchy or parser authority.
        preserved_video_ids = {v.id for v in existing.values()}
        preserved_title_ids = set(session.scalars(select(CatalogTitle.id)))
    if scanning_manifest is not None:
        from .execution_rescan import verify_scanning_locators
        try:
            verify_scanning_locators(session, scanning_manifest)
        except ValueError as exc:
            raise LibrarySafetyError(f'Reorganization requires review: {exc}') from exc
        preserved_title_ids = {
            patch.object_id for patch in scanning_manifest.payload.locator_patches
            if patch.object_kind == 'title'
        }
        for action in scanning_manifest.payload.actions:
            if action.object_kind == 'video':
                preserved_video_ids.add(action.object_id)
            elif action.object_kind == 'subtitle':
                preserved_subtitle_ids.add(action.object_id)
            elif action.object_kind in {'confirmed_no_match', 'unresolved_subtitle'}:
                preserved_unresolved_ids.add(action.object_id)
    # A locator-only execution deliberately separates physical basename from
    # source evidence. Ordinary path inference cannot safely route those rows.
    if any(Path(v.relative_path).name != v.filename and v.id not in preserved_video_ids
            for v in existing.values()):
        raise LibrarySafetyError(
            "Source filename differs from its locator; explicit execution evidence is required."
        )
    for subtitle in session.scalars(select(UnresolvedExternalSubtitle)).all():
        if (not normal_operation and Path(subtitle.relative_path).name != subtitle.filename
                and subtitle.id not in preserved_unresolved_ids):
            raise LibrarySafetyError("Subtitle locator requires explicit execution evidence.")
    seen: set[str] = set()
    for path in iter_videos(root):
        if result.found and result.found % max(1, library_healthcheck_interval_files) == 0:
            try:
                check_library_access(
                    root, timeout_seconds=library_access_timeout_seconds,
                    require_mount=require_mount,
                )
            except LibraryUnavailableError as exc:
                logger.error(
                    "Knihovna přestala být dostupná během skenu; poslední úspěšný soubor=%s",
                    last_successful_file or "žádný",
                )
                raise LibraryUnavailableError(
                    f"Knihovna přestala být dostupná během skenu: {exc}",
                    last_successful_file=last_successful_file, result=result,
                ) from exc
        result.found += 1
        relative = path.relative_to(root)
        key = relative.as_posix()
        seen.add(key)
        video = existing.get(key)
        try:
            stat = path.stat()
            is_new = video is None
            changed = is_new or video.size != stat.st_size or video.mtime_ns != stat.st_mtime_ns
            if is_new:
                video = Video(relative_path=key, root_folder=_root_folder(relative), filename=path.name,
                              size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                              file_type=classify_video(key))
                session.add(video)
            if not changed:
                result.unchanged += 1

            if changed:
                metadata = probe_video(path, timeout_seconds=ffprobe_timeout_seconds)
                video.root_folder = _root_folder(relative)
                if video.id not in preserved_video_ids:
                    video.file_type = classify_video(key)
                video.size, video.mtime_ns = stat.st_size, stat.st_mtime_ns
                video.duration, video.video_codec = metadata["duration"], metadata["video_codec"]
                video.width, video.height = metadata["width"], metadata["height"]
                _sync_audio_tracks(session, video, metadata["audio"])
                _sync_internal_subtitles(session, video, metadata["subtitles"])
                if is_new:
                    result.created += 1
                else:
                    result.updated += 1
            last_successful_file = key
        except (OSError, ProbeError, ValueError) as exc:
            result.errors += 1
            logger.warning("Nelze zpracovat %s: %s", key, exc)
            if key not in existing and video is not None:
                session.expunge(video)

    try:
        check_library_access(
            root, timeout_seconds=library_access_timeout_seconds, require_mount=require_mount
        )
    except LibraryUnavailableError as exc:
        logger.error(
            "Knihovna přestala být dostupná po průchodu; poslední úspěšný soubor=%s",
            last_successful_file or "žádný",
        )
        raise LibraryUnavailableError(
            f"Knihovna přestala být dostupná během skenu před dokončením: {exc}",
            last_successful_file=last_successful_file, result=result,
        ) from exc

    missing = [(key, video) for key, video in existing.items() if key not in seen]
    if not normal_operation and any(video.id in preserved_video_ids for _, video in missing):
        raise LibrarySafetyError('Reorganization requires review: known video missing')
    existing_count = len(existing)
    if existing_count and result.found == 0:
        raise LibrarySafetyError(
            f"Sken nenašel žádná videa, ale databáze jich obsahuje {existing_count}. "
            "Knihovna může být odpojená; databáze nebyla změněna."
        )
    if (
        existing_count
        and len(missing) * 100 > existing_count * MAX_REMOVAL_PERCENT
        and not confirm_deletions
    ):
        percent = len(missing) * 100 / existing_count
        raise LibrarySafetyError(
            f"Sken by odstranil {len(missing)} z {existing_count} videí ({percent:.1f} %). "
            "Knihovna může být odpojená. Zkontrolujte ji a případné odstranění explicitně potvrďte.",
            confirmation_allowed=True,
        )

    # Mazání je záměrně až poslední operace po dokončení průchodu a bezpečnostních kontrolách.
    for _, video in missing:
        for duplicate_copy in list(video.duplicate_copies):
            if duplicate_copy.relative_path in seen:
                duplicate_copy.duplicate_of = None
                duplicate_copy.duplicate_primary_missing = True
        session.delete(video)
        result.removed += 1
    session.flush()
    current_videos = [
        video for video in session.scalars(select(Video)).all()
        if video.relative_path in seen
    ]
    _sync_external_subtitles(session, root, current_videos,
        preserved_ids=preserved_subtitle_ids, preserve_known=bool(normal_operation))
    hierarchy = derive_library_hierarchy([video.relative_path for video in current_videos])
    collections = {
        value.relative_root_path: value
        for value in session.scalars(select(CatalogCollection)).all()
    }
    titles = TitleLocatorIndex(session.scalars(select(CatalogTitle)).all())
    grouping_targets = {
        title.id: target
        for title, target in collection_grouping_authority_targets(session).items()
    }
    protected_collection_paths: set[str] = set()
    # Structural context is only final after the shared inference has run, so a
    # Recap whose Season owner is still a raw path title is retried later
    # instead of being written off as unassigned.
    deferred_reconciliation: list[tuple[Video, CatalogTitle]] = []
    for video in current_videos:
        if video.id in preserved_video_ids:
            continue  # ID/owner/source evidence is authoritative after execution.
        authority_collections = persisted_manual_split_authority_collections(video)
        if video.manual_split_rule_videos:
            authority_is_valid = (
                len(authority_collections) == 1
                and all(
                    link.catalog_title is not None
                    and link.catalog_title.collection is authority_collections[0]
                    for link in video.manual_split_rule_videos
                )
            )
            if authority_is_valid:
                video.catalog_collection = authority_collections[0]
            else:
                protected_collection_paths.update(
                    collection.relative_root_path
                    for collection in authority_collections
                )
                if video.catalog_collection is not None:
                    protected_collection_paths.add(
                        video.catalog_collection.relative_root_path
                    )
                logger.warning(
                    "Video %s má nekonzistentní persistentní manual-split authority; "
                    "scanner jeho hierarchy assignment nemění.",
                    video.relative_path,
                )
            continue
        if is_root_video(video):
            meaningful_collection = meaningful_root_collection(video)
            if meaningful_collection is None:
                assign_video_catalog_title(video, None)
                video.catalog_collection = None
            else:
                if (
                    video.catalog_title
                    and video.catalog_title.collection is not meaningful_collection
                ):
                    assign_video_catalog_title(video, None)
                video.catalog_collection = meaningful_collection
            continue
        identity = hierarchy[video.relative_path]
        collection_data, title_data = identity.collection, identity.title
        legacy_conflict_collection = (
            video.catalog_collection
            if video.catalog_title is None
            and video.catalog_collection is not None
            and video.catalog_collection.hierarchy_status == "conflict"
            and manual_split_titles(video.catalog_collection)
            else None
        )
        if legacy_conflict_collection is not None:
            video.catalog_collection = legacy_conflict_collection
            continue
        preserved_title = preserved_membership_title(video)
        if preserved_title is not None:
            if not reconcile_video_catalog_title(video, preserved_title):
                _defer_structural_reconciliation(
                    deferred_reconciliation, video, preserved_title,
                )
            video.catalog_collection = preserved_title.collection
            continue
        collection = collections.get(collection_data.relative_root_path)
        if collection is None:
            collection = CatalogCollection(
                local_title=collection_data.local_title,
                normalized_local_title=normalize_title(collection_data.local_title),
                relative_root_path=collection_data.relative_root_path,
            )
            session.add(collection)
            session.flush()
            collections[collection.relative_root_path] = collection
        # Videos with their own explicit M:N authority already returned above.
        # Only collection-wide range/pattern authority may defer the ordinary
        # path assignment of the remaining, unrelated videos.
        split_titles = manual_split_rule_titles(collection)
        if split_titles:
            video.catalog_collection = collection
            continue
        candidates = titles.candidates(title_data.relative_root_path)
        if len(candidates) > 1:
            # No Pxx parser exists yet. Preserve existing owner evidence and
            # leave a new file unassigned rather than choosing a locator hit.
            if video.catalog_title is None:
                video.catalog_collection = collection
            collection.hierarchy_status = "review_required"
            protected_collection_paths.add(collection.relative_root_path)
            logger.warning("Ambiguous title locator: %s", title_data.relative_root_path)
            continue
        catalog_title = titles.unique(title_data.relative_root_path)
        if catalog_title is None:
            catalog_title = CatalogTitle(
                local_title=title_data.local_title,
                normalized_local_title=normalize_title(title_data.local_title),
                relative_root_path=title_data.relative_root_path,
            )
            session.add(catalog_title)
            session.flush()
            titles.add(catalog_title)
        # Explicit collection-merge authority wins; a protected manual snapshot
        # then keeps the title's own placement.  Neither decides membership of
        # this video: that already followed from its own canonical path.
        assignment_collection = grouping_targets.get(
            catalog_title.id,
            structural_placement_collection(catalog_title, collection),
        )
        video.catalog_collection = assignment_collection
        catalog_title.collection = assignment_collection
        if (not manual_hierarchy_snapshot_requires_preservation(catalog_title)
                and catalog_title.id not in preserved_title_ids):
            catalog_title.part_type = title_data.part_type
            catalog_title.season_number = title_data.season_number
            catalog_title.part_number = title_data.part_number
            catalog_title.season_label = title_data.season_label
            catalog_title.original_folder_name = title_data.original_folder_name
            catalog_title.sort_order = title_data.sort_order
        if not reconcile_video_catalog_title(video, catalog_title):
            _defer_structural_reconciliation(
                deferred_reconciliation, video, catalog_title,
            )
    session.flush()
    videos_by_collection_path: dict[str, list[Video]] = {}
    for video in current_videos:
        if video.catalog_collection is not None:
            videos_by_collection_path.setdefault(
                video.catalog_collection.relative_root_path, []
            ).append(video)
    for path, collection_videos in videos_by_collection_path.items():
        collection = collections[path]
        if not normal_operation and all(v.id in preserved_video_ids for v in collection_videos):
            protected_collection_paths.add(path)
            continue
        collection.local_period_hint = extract_local_period_hint(collection.local_title)
        if manual_split_titles(collection):
            manual_split = evaluate_persisted_manual_split(
                collection,
                [v for v in collection_videos if v.id not in preserved_video_ids],
            )
            if historical_manual_split_ambiguities(collection, manual_split):
                protected_collection_paths.add(path)
                continue
            apply_manual_split_decisions(
                manual_split,
                collection,
                allow_invalid_recap_review=True,
            )
            continue
    session.flush()
    apply_collection_grouping_authority(session)
    videos_by_title: dict[int, list[Video]] = {}
    videos_by_collection_id: dict[int, list[Video]] = {}
    for video in current_videos:
        if video.catalog_title_id is not None:
            videos_by_title.setdefault(video.catalog_title_id, []).append(video)
        if video.catalog_collection_id is not None:
            videos_by_collection_id.setdefault(
                video.catalog_collection_id, []
            ).append(video)
    session.expire_all()
    deferred_by_collection: dict[int, list[tuple[Video, CatalogTitle]]] = {}
    for video, title in deferred_reconciliation:
        owner = title.collection
        if owner is not None and owner.id is not None:
            deferred_by_collection.setdefault(owner.id, []).append((video, title))
    for collection in session.scalars(select(CatalogCollection).options(
        selectinload(CatalogCollection.titles).selectinload(CatalogTitle.metadata_record)
    )).all():
        if collection.relative_root_path in protected_collection_paths:
            continue
        collection_videos = videos_by_collection_id.get(collection.id)
        if collection_videos is None:
            recalculate_collection_numbering(collection, videos_by_title)
            continue
        finalize_collection_hierarchy(collection, collection_videos,
            preserved_title_ids=preserved_title_ids if normal_operation else frozenset())
        if _retry_deferred_reconciliation(
            session, collection, deferred_by_collection.get(collection.id, ()),
        ):
            finalize_collection_hierarchy(collection, collection_videos,
                preserved_title_ids=preserved_title_ids if normal_operation else frozenset())
    for video, title in deferred_reconciliation:
        if video.catalog_title is None:
            logger.warning(
                "Video %s zůstává pro review: Recap nemá Season kontext.",
                video.relative_path,
            )
    if scanning_manifest is not None or normal_operation:
        from app.target_execution_guard import _database_path, _require_no_evidence
        # Recheck physical/guard evidence before committing, including changes
        # that occurred during probe or subtitle reads. Failures roll back all work.
        try:
            checked = _require_no_evidence(_database_path(session))
            if normal_operation and checked != normal_operation:
                raise ValueError('normal-operation admission changed during scan')
        except Exception as exc:
            raise LibrarySafetyError(f'Reorganization requires review: {exc}') from exc
    session.commit()
    logger.info("Sken dokončen: found=%d created=%d updated=%d unchanged=%d removed=%d errors=%d",
                result.found, result.created, result.updated, result.unchanged, result.removed, result.errors)
    return result


def _defer_structural_reconciliation(
    deferred: list[tuple[Video, CatalogTitle]],
    video: Video,
    title: CatalogTitle,
) -> None:
    """Remember an assignment that only the final structural context can decide."""
    if video.catalog_title is None:
        deferred.append((video, title))


def _retry_deferred_reconciliation(
    session: Session,
    collection: CatalogCollection,
    deferred: Sequence[tuple[Video, CatalogTitle]],
) -> bool:
    """Re-apply refused assignments against the already inferred structure.

    ``apply_automatic_structural_inference`` runs inside the shared finalization,
    so a direct-root part becomes an authoritative Season only after every video
    has been placed.  A Recap rejected against the raw path type is therefore
    retried once the collection is final; the scanner stays tolerant and simply
    leaves it unassigned for review when the context is genuinely missing.
    """
    applied = False
    for video, title in deferred:
        if video.catalog_title is not None:
            continue
        if reconcile_video_catalog_title(video, title):
            video.catalog_collection = collection
            applied = True
    if applied:
        session.flush()
    return applied


def scan_library(
    session: Session,
    root: Path,
    *,
    require_mount: bool = False,
    confirm_deletions: bool = False,
    ffprobe_timeout_seconds: float = 60,
    library_access_timeout_seconds: float = 10,
    library_healthcheck_interval_files: int = 25,
    execution_manifest: ExecutionManifest | None = None,
    execution_cleanup=None,
) -> ScanResult:
    if execution_manifest is not None:
        from .execution_rescan import require_unstarted_execution_session
        try:
            require_unstarted_execution_session(session)
        except ValueError as exc:
            # This transaction belongs to the caller. In particular, do not
            # let the ordinary scan error handler roll it back.
            raise LibrarySafetyError(f"Execution rescan STOP: {exc}") from exc
    from contextlib import ExitStack
    from app.maintenance import MaintenanceBusy, MaintenanceStopped
    from app.target_execution_guard import NormalOperation, ordinary_scan_admission
    with ExitStack() as admissions:
        scanning_manifest = None
        if execution_manifest is None:
            try:
                scanning_manifest = admissions.enter_context(
                    ordinary_scan_admission(session, root, allow_completed_scan=True))
            except MaintenanceBusy:
                raise
            except MaintenanceStopped as exc:
                raise LibrarySafetyError(f"Reorganization requires review: {exc}") from exc
        normal_operation = scanning_manifest if isinstance(scanning_manifest, NormalOperation) else None
        if normal_operation:
            scanning_manifest = None
        if scanning_manifest is not None or normal_operation:
            from .execution_rescan import require_unstarted_execution_session
            try:
                require_unstarted_execution_session(session)
            except ValueError as exc:
                raise LibrarySafetyError(f'Reorganization requires review: {exc}') from exc
            session.expire_all()
        with writer_admission(session):
            gate = maintenance_for(session)
            if gate is not None:
                gate.validate_root(root)
            try:
                if execution_manifest is not None or scanning_manifest is not None:
                    # SCANNING retains the exact post-state needed for NORMAL.
                    # Ordinary writes are admitted only after explicit completion.
                    from .execution_rescan import verify_execution_rescan
                    try:
                        if require_mount and not is_on_mounted_source(root):
                            raise ValueError("execution library is not on a mounted source")
                        cleanup = execution_cleanup
                        if scanning_manifest is not None:
                            from app.target_execution_guard import _database_path, _guard_state, _cleanup_from_guard
                            database = _database_path(session)
                            with _guard_state(database) as (_, _, _, raw):
                                cleanup = _cleanup_from_guard(database, scanning_manifest, raw)
                        count = verify_execution_rescan(session, root, execution_manifest or scanning_manifest, cleanup=cleanup)
                    except (ValueError, TypeError, OSError) as exc:
                        raise LibrarySafetyError(f"Execution rescan STOP: {exc}") from exc
                    session.rollback()  # End the read transaction without a write lifecycle.
                    return ScanResult(found=count, unchanged=count)
                return _scan_library(
                    session,
                    root,
                    require_mount=require_mount,
                    confirm_deletions=confirm_deletions,
                    ffprobe_timeout_seconds=ffprobe_timeout_seconds,
                    library_access_timeout_seconds=library_access_timeout_seconds,
                    library_healthcheck_interval_files=library_healthcheck_interval_files,
                    scanning_manifest=scanning_manifest,
                    normal_operation=normal_operation,
                )
            except Exception:
                session.rollback()
                logger.exception("Sken byl vrácen zpět kvůli neočekávané chybě")
                raise
