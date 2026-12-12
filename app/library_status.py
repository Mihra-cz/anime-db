"""Shared inventory and read-only coverage for the SHA-256 catalog."""

from dataclasses import dataclass

from sqlalchemy import func, literal, select, text, union_all
from sqlalchemy.orm import Session

from .models import ExternalSubtitle, FileHash, UnresolvedExternalSubtitle, Video
from .target_planner import import_namespace, relative_locator_safe


FILES = FileHash.__table__
CATALOG = union_all(
    select(Video.relative_path, literal(1).label("video")),
    select(ExternalSubtitle.relative_path, literal(0).label("video")),
    select(UnresolvedExternalSubtitle.relative_path, literal(0).label("video")),
).subquery()
PATHS = select(CATALOG.c.relative_path, func.max(CATALOG.c.video).label("video")).group_by(
    CATALOG.c.relative_path
).subquery()


def eligible_hash_path(path: str) -> bool:
    return (isinstance(path, str) and relative_locator_safe(path)
            and "\x00" not in path and not import_namespace(path))


@dataclass(frozen=True)
class HashProgress:
    videos_done: int
    videos_total: int
    subtitles_done: int
    subtitles_total: int

    @property
    def video_percent(self) -> int | None:
        return 100 * self.videos_done // self.videos_total if self.videos_total else None

    @property
    def complete(self) -> bool:
        return self.videos_done == self.videos_total and self.subtitles_done == self.subtitles_total

    @property
    def label(self) -> str:
        return "Hotovo" if self.complete else "Rozpracováno"


def hash_progress(session: Session) -> HashProgress | None:
    if session.get_bind().dialect.name != "sqlite" or not session.scalar(text(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'file_hashes'"
    )):
        return None

    # Use the same distinct path catalog and path checks as the worker.
    paths = session.execute(select(
        PATHS.c.relative_path, PATHS.c.video, FILES.c.relative_path.is_not(None),
    ).outerjoin(FILES, PATHS.c.relative_path == FILES.c.relative_path))
    videos_done = videos_total = subtitles_done = subtitles_total = 0
    for path, is_video, hashed in paths:
        if not eligible_hash_path(path):
            continue
        if is_video:
            videos_total += 1
            videos_done += hashed
        else:
            subtitles_total += 1
            subtitles_done += hashed
    return HashProgress(videos_done, videos_total, subtitles_done, subtitles_total)
