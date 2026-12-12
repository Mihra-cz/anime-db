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
import re
from pathlib import Path
import signal
import sqlite3
import stat
from tempfile import NamedTemporaryFile
from threading import Event
from time import monotonic

from sqlalchemy import CheckConstraint, event, inspect, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.completeness_decisions import DECISIONS, known_application_tables
from app.config import get_settings
from app.database import make_engine
from app.library_status import CATALOG, FILES, PATHS, eligible_hash_path, hash_progress
from app.maintenance import MaintenanceStopped
from app.migrations import (
    STARTUP_COMPATIBILITY_VERSION, _check_hash_migration_integrity,
    migrate_hash_catalog_schema, rollback_hash_catalog_schema,
)
from app.scanner.service import check_library_access, LibraryUnavailableError
from app.target_execution_guard import (
    NormalOperation, _guard_state, database_path_from_url, ordinary_scan_admission,
)

LOG = logging.getLogger(__name__)
CHUNK_BYTES = 256 * 1024
MIB = 1024 * 1024
CURSORS = ("subtitles", "videos")
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
# The host still needs a fresh lifecycle check before stopping its timer.
COMPLETION_CANDIDATE = 3


@dataclass
class BatchResult:
    hashed: int = 0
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
    if not eligible_hash_path(locator):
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


def _require_normal_manifest(state, manifest_id):
    if not isinstance(state, NormalOperation) or state.manifest_id != manifest_id:
        raise ValueError("NORMAL execution guard differs from the completed manifest")


def _page(engine, lane, cursor, limit):
    query = (
        select(PATHS)
        .outerjoin(FILES, PATHS.c.relative_path == FILES.c.relative_path)
        .where(FILES.c.relative_path.is_(None), PATHS.c.video == (lane == "videos"))
        .order_by(PATHS.c.relative_path)
        .limit(limit)
    )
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
    write = insert(FILES).values(
        relative_path=locator, sha256=digest, size_bytes=size, mtime_ns=mtime_ns, ctime_ns=ctime_ns,
    ).on_conflict_do_nothing(index_elements=[FILES.c.relative_path])
    with engine.begin() as connection:
        still_catalogued = connection.scalar(
            select(select(CATALOG.c.relative_path).where(CATALOG.c.relative_path == locator).exists()))
        if stop.is_set():
            return None
        if not still_catalogued:
            return "changed"
        inserted = connection.execute(write).rowcount
        if stop.is_set():
            connection.rollback()
            return None
    return "hashed" if inserted else None


def _process(engine, root, row, rate, stop):
    with _open_file(root, row.relative_path) as (fd, before):
        digest = _digest(fd, before, rate, stop)
        if digest is None:
            return None
        with _open_file(root, row.relative_path) as (_, current):
            if _identity(before) != _identity(current):
                raise FileChanged("Library path was replaced during hashing")
        return _store(engine, row.relative_path, digest, before, stop)


def _subtitle_size(root, row):
    try:
        with _open_file(root, row.relative_path) as (_, info):
            return info.st_size
    except (OSError, ValueError):
        return math.inf


def run_batch(engine, root, state_dir, *, rate_mib=8, budget_seconds=1800,
              max_candidates=64, max_videos=8, require_mount=False, stop=None, manifest_id=None):
    """Run one bounded pass over catalogued paths without a stored hash."""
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
    with _exclusive(state_dir / "hash-catalog.lock"), ordinary_scan_admission(engine, root) as guard:
        if manifest_id is not None:
            _require_normal_manifest(guard, manifest_id)
        _assert_library(root, require_mount)
        cursors = _load_cursors(cursor_file)
        try:
            for lane in CURSORS:
                if stop.is_set() or monotonic() >= deadline:
                    break
                rows = _page(engine, lane, cursors.get(lane, ""), max_candidates)
                if lane == "subtitles":
                    order = sorted((row for row in rows if eligible_hash_path(row.relative_path)),
                                   key=lambda row: _subtitle_size(root, row))
                else:
                    order = rows
                for row in order:
                    if stop.is_set() or monotonic() >= deadline or (row.video and videos >= max_videos):
                        break
                    if row.relative_path not in attempted and eligible_hash_path(row.relative_path):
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


def _existing_engine(database_url, *, read_only=False):
    path = database_path_from_url(make_url(database_url))
    if path is None or not path.is_file():
        raise ValueError("An existing file-backed SQLite database is required")
    mode = "ro" if read_only else "rw"
    engine = make_engine(f"sqlite:///{path.as_uri()}?mode={mode}&uri=true")

    @event.listens_for(engine, "connect")
    def short_busy_timeout(connection, _record):
        connection.execute("PRAGMA busy_timeout=100")

    return engine, path


def _validate_catalog_schema(connection):
    schema = inspect(connection)
    if (connection.exec_driver_sql("PRAGMA user_version").scalar() != STARTUP_COMPATIBILITY_VERSION
            or not known_application_tables(set(schema.get_table_names()), lambda:
                connection.exec_driver_sql(f"PRAGMA table_info({DECISIONS.name})").all())):
        raise ValueError("Existing SQLite v9 hash catalog schema required")
    columns = [(col["name"], str(col["type"]), col["nullable"]) for col in schema.get_columns(FILES.name)]
    expected = [(col.name, str(col.type), col.nullable) for col in FILES.columns]
    checks = {(check["name"], check["sqltext"]) for check in schema.get_check_constraints(FILES.name)}
    expected_checks = {(constraint.name, str(constraint.sqltext)) for constraint in FILES.constraints
                       if isinstance(constraint, CheckConstraint)}
    if (columns != expected or checks != expected_checks
            or schema.get_pk_constraint(FILES.name)["constrained_columns"] != ["relative_path"]
            or not any(index["name"] == "ix_file_hashes_sha256_size"
                       and index["column_names"] == ["sha256", "size_bytes"]
                       and not index["unique"] for index in schema.get_indexes(FILES.name))):
        raise ValueError("Unexpected hash catalog schema")


def _catalog_complete(session):
    coverage = hash_progress(session)
    if coverage is None:
        raise ValueError("Hash catalog schema is required")
    return coverage.complete


def _lifecycle_check(engine, database, root, manifest_id):
    _assert_library(root, require_mount=True)
    with _guard_state(database) as (state, *_):
        _require_normal_manifest(state, manifest_id)
        with engine.begin() as connection, Session(bind=connection) as session:
            _validate_catalog_schema(connection)
            _check_hash_migration_integrity(connection)
            return _catalog_complete(session)


def _manifest_sha(value):
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("a 64-digit lowercase manifest SHA is required")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--lifecycle-check", type=_manifest_sha, metavar="MANIFEST_SHA")
    mode.add_argument("--migrate-schema", action="store_true")
    mode.add_argument("--rollback-schema", type=Path, metavar="HASH_EXPORT_JSONL")
    parser.add_argument("--lifecycle-exit", action="store_true")
    parser.add_argument("--lifecycle-manifest", type=_manifest_sha, metavar="MANIFEST_SHA")
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--rate-mib", type=float, default=8)
    parser.add_argument("--budget-seconds", type=float, default=1800)
    parser.add_argument("--max-candidates", type=int, default=64)
    parser.add_argument("--max-videos", type=int, default=8)
    args = parser.parse_args(argv)
    lifecycle_check = args.lifecycle_check is not None
    if args.lifecycle_exit and not args.once:
        parser.error("--lifecycle-exit requires --once")
    if args.lifecycle_manifest is not None and not args.lifecycle_exit:
        parser.error("--lifecycle-manifest requires --once and --lifecycle-exit")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    try:
        engine, database = _existing_engine(settings.database_url, read_only=lifecycle_check)
        try:
            state = args.state_dir or database.parent
            if lifecycle_check:
                complete = _lifecycle_check(engine, database, settings.anime_path, args.lifecycle_check)
                print(json.dumps({"complete": complete}, separators=(",", ":")))
            elif args.once:
                stop = Event()
                signal.signal(signal.SIGTERM, lambda *_: stop.set())
                result = run_batch(
                    engine, settings.anime_path, state, rate_mib=args.rate_mib,
                    budget_seconds=args.budget_seconds, max_candidates=args.max_candidates,
                    max_videos=args.max_videos, require_mount=settings.require_mount, stop=stop,
                    manifest_id=args.lifecycle_manifest)
                LOG.info("hashed=%d unavailable=%d changed=%d interrupted=%s",
                         result.hashed, result.unavailable, result.changed, stop.is_set())
                if args.lifecycle_exit and not (result.unavailable or result.changed or stop.is_set()):
                    with Session(engine) as session:
                        if _catalog_complete(session) and not stop.is_set():
                            return COMPLETION_CANDIDATE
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
    except DatabaseError as exc:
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
