"""Read-only home-page progress for the existing SHA-256 catalog."""

from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .target_planner import import_namespace, relative_locator_safe
from .tools.hash_catalog import FILES, PATHS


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
    def label(self) -> str:
        if self.videos_done == self.videos_total and self.subtitles_done == self.subtitles_total:
            return "Hotovo"
        return "Rozpracováno"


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
        if not relative_locator_safe(path) or "\x00" in path or import_namespace(path):
            continue
        if is_video:
            videos_total += 1
            videos_done += hashed
        else:
            subtitles_total += 1
            subtitles_done += hashed
    return HashProgress(videos_done, videos_total, subtitles_done, subtitles_total)
