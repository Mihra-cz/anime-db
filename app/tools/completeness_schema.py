"""Install or export and remove the D2 decision table on a stopped SQLite v9 installation."""
from contextlib import contextmanager
import argparse
import json
import os
from pathlib import Path
import stat

from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError

from app.completeness_decisions import DECISIONS, decision_columns_match
from app.config import get_settings
from app.database import Base, make_engine
from app.maintenance import MaintenanceStopped, protected_writer
from app.migrations import _check_hash_migration_integrity
from app.target_execution_guard import ordinary_scan_admission
from app.tools.hash_catalog import _exclusive


def _check_schema(connection) -> bool:
    if connection.dialect.name != "sqlite" or connection.exec_driver_sql(
        "PRAGMA user_version"
    ).scalar() != 9:
        raise ValueError("Completeness decisions require SQLite v9")
    schema = inspect(connection)
    tables = set(schema.get_table_names())
    if tables - {DECISIONS.name} != set(Base.metadata.tables):
        raise ValueError("Expected the existing SQLite v9 table set including file_hashes")
    if DECISIONS.name not in tables:
        return False
    if (
        not decision_columns_match(connection.exec_driver_sql(f"PRAGMA table_info({DECISIONS.name})"))
        or {check["name"] for check in schema.get_check_constraints(DECISIONS.name)}
        != {"ck_completeness_collection", "ck_completeness_decision_scope"}
    ):
        raise ValueError("Unexpected Completeness decisions schema")
    return True


@protected_writer
def migrate_decisions_schema(engine) -> bool:
    with engine.begin() as connection:
        _check_hash_migration_integrity(connection)
        if _check_schema(connection):
            return False
        DECISIONS.create(connection)
        _check_hash_migration_integrity(connection)
        return True


@protected_writer
def rollback_decisions_schema(engine, export_path: Path) -> None:
    with engine.begin() as connection:
        _check_hash_migration_integrity(connection)
        if not _check_schema(connection):
            raise ValueError("Completeness decisions schema is absent")
        fd = os.open(export_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            rows = connection.execute(select(DECISIONS).order_by(*DECISIONS.primary_key.columns))
            for row in rows.mappings():
                record = dict(row)
                record["authority"] = json.loads(record["authority"])
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
            output.flush()
            os.fsync(output.fileno())
        directory = os.open(export_path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        DECISIONS.drop(connection)
        _check_hash_migration_integrity(connection)


@contextmanager
def _offline_database(database: Path, state: Path):
    if not state.is_dir() or state != state.resolve():
        raise ValueError("An existing absolute state directory without symlinks is required")
    if database != database.resolve():
        raise ValueError("An absolute SQLite path without symlinks is required")
    with _exclusive(state / "runtime.lock", create=False), _exclusive(state / "hash-catalog.lock"):
        info = database.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("SQLite must be an existing regular independent file")
        if any(database.parent.glob(database.name + "-*")):
            raise ValueError("SQLite sidecars require offline diagnosis")
        engine = make_engine(f"sqlite:///{database.as_uri()}?mode=rw&uri=true")
        try:
            with ordinary_scan_admission(engine, get_settings().anime_path):
                yield engine
        finally:
            engine.dispose()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--migrate", action="store_true")
    mode.add_argument("--rollback", metavar="NEW_EXPORT_JSONL", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.rollback is not None and (
            args.rollback.parent != Path(".") or args.rollback.suffix != ".jsonl"
        ):
            raise ValueError("Use a new JSONL filename in the state directory")
        with _offline_database(args.database, args.state_dir) as engine:
            if args.migrate:
                created = migrate_decisions_schema(engine)
                print("Completeness decisions created" if created else "Completeness decisions already installed")
            else:
                export = args.state_dir / args.rollback
                rollback_decisions_schema(engine, export)
                print(f"Completeness decisions removed. Export: {export}")
    except (MaintenanceStopped, OSError, SQLAlchemyError, ValueError) as exc:
        print(f"STOP: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
