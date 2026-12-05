"""Populate the file hash cache from the existing AnimeDB inventory."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import fcntl
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import signal
import sqlite3
import stat
from tempfile import NamedTemporaryFile
from threading import Event
from time import monotonic

from sqlalchemy import event, func, literal, select, union_all
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.database import make_engine
from app.maintenance import MaintenanceStopped
from app.migrations import migrate_hash_catalog_schema, rollback_hash_catalog_schema
from app.models import ExternalSubtitle, FileHash, UnresolvedExternalSubtitle, Video
from app.scanner.service import check_library_access, LibraryUnavailableError
from app.target_execution_guard import database_path_from_url, ordinary_scan_admission
from app.target_planner import import_namespace, relative_locator_safe

LOG = logging.getLogger(__name__)
CHUNK_BYTES = 256 * 1024
MIB = 1024 * 1024
CURSORS = ("subtitles", "videos", "previous")
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILES = FileHash.__table__
CATALOG = union_all(
    select(Video.relative_path, literal(1).label("video")),
    select(ExternalSubtitle.relative_path, literal(0).label("video")),
    select(UnresolvedExternalSubtitle.relative_path, literal(0).label("video")),
).subquery()
PATHS = select(CATALOG.c.relative_path, func.max(CATALOG.c.video).label("video")).group_by(
    CATALOG.c.relative_path
).subquery()


@dataclass
class BatchResult:
    hashed: int = 0
    valid: int = 0
    unavailable: int = 0
    changed: int = 0


@contextmanager
def _exclusive(path, *, create=True):
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags |= os.O_CREAT
    fd = os.open(path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"Invalid lock file: {path}")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def _open_file(root, locator):
    if not relative_locator_safe(locator) or "\x00" in locator or import_namespace(locator):
        raise ValueError("Unsafe or excluded library locator")
    parts = locator.split("/")
    with ExitStack() as stack:
        directory = os.open("/", DIRECTORY_FLAGS)
        stack.callback(os.close, directory)
        for part in (*root.absolute().parts[1:], *parts[:-1]):
            directory = os.open(part, DIRECTORY_FLAGS, dir_fd=directory)
            stack.callback(os.close, directory)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Expected a regular media file")
        yield fd, info


def _metadata(info):
    ctime_ns = info.st_ctime_ns if info.st_ctime_ns > 0 else None
    return info.st_size, info.st_mtime_ns, ctime_ns


def _identity(info):
    return info.st_dev, info.st_ino, _metadata(info)


def _assert_library(root, require_mount):
    if require_mount:
        check_library_access(root, require_mount=True)
        if not os.statvfs(root).f_flag & os.ST_RDONLY:
            raise LibraryUnavailableError("Hash catalog requires a read-only mount")
    elif not root.is_dir():
        raise LibraryUnavailableError("Hash catalog media directory is unavailable")


def _page(engine, lane, cursor, limit):
    query = select(PATHS, FILES.c.sha256, FILES.c.size_bytes, FILES.c.mtime_ns, FILES.c.ctime_ns)
    query = query.outerjoin(FILES, PATHS.c.relative_path == FILES.c.relative_path)
    if lane == "previous":
        query = query.where(FILES.c.relative_path.is_not(None))
    else:
        query = query.where(FILES.c.relative_path.is_(None), PATHS.c.video == (lane == "videos"))
    query = query.order_by(PATHS.c.relative_path).limit(limit)
    with engine.connect() as connection:
        rows = connection.execute(query.where(PATHS.c.relative_path > cursor)).all()
        if not rows and cursor:
            rows = connection.execute(query).all()
        return rows


def _load_cursors(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    if isinstance(data, dict):
        return {key: data[key] for key in CURSORS if isinstance(data.get(key), str)}
    return {}


def _save_cursors(path, cursors):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(cursors, stream)
            stream.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class FileChanged(ValueError):
    pass


def _digest(fd, before, rate, stop):
    digest = hashlib.sha256()
    next_read = monotonic()
    size = 0
    while not stop.is_set():
        if stop.wait(max(0.0, next_read - monotonic())):
            return None
        started = monotonic()
        chunk = os.read(fd, CHUNK_BYTES)
        if not chunk:
            break
        next_read = started + len(chunk) / rate
        size += len(chunk)
        if size > before.st_size:
            raise FileChanged("File grew during hashing")
        digest.update(chunk)
    if stop.is_set():
        return None
    if size != before.st_size or _identity(before) != _identity(os.fstat(fd)):
        raise FileChanged("File changed during hashing")
    return digest.hexdigest()


def _store(engine, locator, digest, info, stop):
    size, mtime_ns, ctime_ns = _metadata(info)
    values = dict(sha256=digest, size_bytes=size, mtime_ns=mtime_ns, ctime_ns=ctime_ns)
    upsert = insert(FILES).values(relative_path=locator, **values).on_conflict_do_update(
        index_elements=[FILES.c.relative_path], set_=values)
    with engine.begin() as connection:
        still_catalogued = connection.scalar(
            select(select(CATALOG.c.relative_path).where(CATALOG.c.relative_path == locator).exists()))
        if stop.is_set() or not still_catalogued:
            return False
        connection.execute(upsert)
        if stop.is_set():
            connection.rollback()
            return False
    return True


def _process(engine, root, row, rate, stop):
    with _open_file(root, row.relative_path) as (fd, before):
        if row.sha256 and _metadata(before) == (row.size_bytes, row.mtime_ns, row.ctime_ns):
            return "valid"
        digest = _digest(fd, before, rate, stop)
        if digest is None:
            return None
        with _open_file(root, row.relative_path) as (_, current):
            if _identity(before) != _identity(current):
                raise FileChanged("Library path was replaced during hashing")
        if _store(engine, row.relative_path, digest, before, stop):
            return "hashed"
    return None if stop.is_set() else "changed"


def _subtitle_size(root, row):
    try:
        with _open_file(root, row.relative_path) as (_, info):
            return info.st_size
    except (OSError, ValueError):
        return math.inf


def run_batch(engine, root, state_dir, *, rate_mib=8, budget_seconds=1800,
              max_candidates=64, max_videos=8, require_mount=False, stop=None):
    """Run one bounded pass. Positions control fairness; results live in SQLite."""
    if (not math.isfinite(rate_mib) or rate_mib <= 0
            or not math.isfinite(budget_seconds) or budget_seconds <= 0
            or max_candidates < 1 or max_videos < 1):
        raise ValueError("Hash batch limits must be positive and finite")
    stop = stop if stop is not None else Event()
    deadline = monotonic() + budget_seconds
    result = BatchResult()
    videos = 0
    attempted = set()
    cursor_file = state_dir / "hash-catalog-cursors.json"
    with _exclusive(state_dir / "hash-catalog.lock"), ordinary_scan_admission(engine, root):
        _assert_library(root, require_mount)
        cursors = _load_cursors(cursor_file)
        try:
            for lane in CURSORS:
                if stop.is_set() or monotonic() >= deadline:
                    break
                rows = _page(engine, lane, cursors.get(lane, ""), max_candidates)
                if lane == "subtitles":
                    order = sorted(rows, key=lambda row: _subtitle_size(root, row))
                else:
                    order = rows
                for row in order:
                    if stop.is_set() or monotonic() >= deadline or (row.video and videos >= max_videos):
                        break
                    if row.relative_path not in attempted and not import_namespace(row.relative_path):
                        attempted.add(row.relative_path)
                        try:
                            outcome = _process(engine, root, row, rate_mib * MIB, stop)
                        except FileChanged as exc:
                            outcome = "changed"
                            LOG.info("%s: %s", row.relative_path, exc)
                        except (OSError, ValueError) as exc:
                            outcome = "unavailable"
                            LOG.warning("%s: %s", row.relative_path, exc)
                            _assert_library(root, require_mount)
                        if outcome:
                            setattr(result, outcome, getattr(result, outcome) + 1)
                            videos += outcome == "hashed" and row.video
                    if lane != "subtitles" and not stop.is_set():
                        cursors[lane] = row.relative_path
                else:
                    if rows and lane == "subtitles":
                        cursors[lane] = rows[-1].relative_path
        finally:
            _save_cursors(cursor_file, cursors)
    return result


def _existing_engine(database_url):
    path = database_path_from_url(make_url(database_url))
    if path is None or not path.is_file():
        raise ValueError("An existing file-backed SQLite database is required")
    engine = make_engine(f"sqlite:///{path.as_uri()}?mode=rw&uri=true")

    @event.listens_for(engine, "connect")
    def short_busy_timeout(connection, _record):
        connection.execute("PRAGMA busy_timeout=100")

    return engine, path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--migrate-schema", action="store_true")
    mode.add_argument("--rollback-schema", type=Path, metavar="HASH_EXPORT_JSONL")
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--rate-mib", type=float, default=8)
    parser.add_argument("--budget-seconds", type=float, default=1800)
    parser.add_argument("--max-candidates", type=int, default=64)
    parser.add_argument("--max-videos", type=int, default=8)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    try:
        engine, database = _existing_engine(settings.database_url)
        try:
            state = args.state_dir or database.parent
            if args.once:
                stop = Event()
                signal.signal(signal.SIGTERM, lambda *_: stop.set())
                result = run_batch(
                    engine, settings.anime_path, state, rate_mib=args.rate_mib,
                    budget_seconds=args.budget_seconds, max_candidates=args.max_candidates,
                    max_videos=args.max_videos, require_mount=settings.require_mount, stop=stop)
                LOG.info("hashed=%d valid=%d unavailable=%d changed=%d interrupted=%s",
                         result.hashed, result.valid, result.unavailable, result.changed, stop.is_set())
            else:
                if args.state_dir is None:
                    raise ValueError("Schema changes require --state-dir for the stopped installation")
                with (_exclusive(state / "runtime.lock", create=False),
                      _exclusive(state / "hash-catalog.lock"),
                      ordinary_scan_admission(engine, settings.anime_path)):
                    if args.migrate_schema:
                        LOG.info("Hash schema created=%s", migrate_hash_catalog_schema(engine))
                    else:
                        rollback_hash_catalog_schema(engine, args.rollback_schema)
                        LOG.info("Hash schema rolled back. Saved: %s", args.rollback_schema)
        finally:
            engine.dispose()
    except OperationalError as exc:
        if (getattr(exc.orig, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            LOG.warning("SQLite busy; hash operation deferred")
            return 0 if args.once else 1
        LOG.error("Hash catalog: %s", exc)
        return 1
    except (LibraryUnavailableError, MaintenanceStopped, OSError, ValueError) as exc:
        LOG.error("Hash catalog: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
