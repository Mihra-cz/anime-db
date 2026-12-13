"""Manage the offline Completeness extensions on a stopped SQLite v9 installation."""
from contextlib import contextmanager
import argparse
import json
import os
from pathlib import Path
import stat

from sqlalchemy import CheckConstraint, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateIndex, CreateTable

from app.completeness_decisions import (
    AUTHORITIES, DECISIONS, OFFLINE_EXTENSIONS, extension_columns_match,
)
from app.config import get_settings
from app.database import Base, make_engine
from app.maintenance import MaintenanceStopped, protected_writer
from app.migrations import _check_hash_migration_integrity
from app.target_execution_guard import ordinary_scan_admission
from app.tools.hash_catalog import _exclusive


def _check_schema(connection) -> set[str]:
    if connection.dialect.name != "sqlite" or connection.exec_driver_sql(
        "PRAGMA user_version"
    ).scalar() != 9:
        raise ValueError("Completeness decisions require SQLite v9")
    schema = inspect(connection)
    tables = set(schema.get_table_names())
    if tables - OFFLINE_EXTENSIONS.keys() != set(Base.metadata.tables):
        raise ValueError("Expected the existing SQLite v9 table set including file_hashes")
    installed = tables & OFFLINE_EXTENSIONS.keys()
    for name in installed:
        table = OFFLINE_EXTENSIONS[name]
        expected_checks = {
            c.name for c in table.constraints if isinstance(c, CheckConstraint)
        }
        indexes = {
            (i["name"], tuple(i["column_names"]), bool(i["unique"]))
            for i in schema.get_indexes(name)
        }
        expected_indexes = {
            (i.name, tuple(i.columns.keys()), i.unique) for i in table.indexes
        }
        if (
            not extension_columns_match(table, connection.exec_driver_sql(f"PRAGMA table_info({name})"))
            or {check["name"] for check in schema.get_check_constraints(name)} != expected_checks
            or indexes != expected_indexes
        ):
            raise ValueError(f"Unexpected Completeness extension schema: {name}")
    return installed


def _migrate_extension(engine, table) -> bool:
    with engine.begin() as connection:
        _check_hash_migration_integrity(connection)
        if table.name in _check_schema(connection):
            return False
        table.create(connection)
        _check_hash_migration_integrity(connection)
        return True


@protected_writer
def migrate_decisions_schema(engine) -> bool:
    return _migrate_extension(engine, DECISIONS)


@protected_writer
def migrate_authority_schema(engine) -> bool:
    return _migrate_extension(engine, AUTHORITIES)


def _export_extension(connection, table, export_path: Path) -> None:
    directory = os.open(export_path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(
            export_path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600, dir_fd=directory,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            rows = connection.execute(select(table).order_by(*table.primary_key.columns))
            for row in rows.mappings():
                record = dict(row)
                if table is DECISIONS:
                    record["authority"] = json.loads(record["authority"])
                try:
                    line = json.dumps(record, ensure_ascii=False) + "\n"
                except TypeError as exc:
                    raise ValueError(f"Unable to encode {table.name} row for JSONL export") from exc
                if output.write(line) != len(line):
                    raise OSError("Incomplete Completeness JSONL export write")
            output.flush()
            os.fsync(output.fileno())
        os.fsync(directory)
    finally:
        os.close(directory)


def _authority_objects(connection):
    return {
        (kind, name): " ".join(sql.split()) if sql is not None else None
        for kind, name, sql in connection.exec_driver_sql(
            "SELECT type, name, sql FROM main.sqlite_schema WHERE tbl_name = ?",
            (AUTHORITIES.name,),
        )
    }


def _check_authority_rollback_schema(connection) -> None:
    # Validate CHECK expressions and partial index predicates, not just names.
    ddl = {("table", AUTHORITIES.name): CreateTable(AUTHORITIES)}
    ddl.update({("index", index.name): CreateIndex(index) for index in AUTHORITIES.indexes})
    expected = {
        key: " ".join(str(statement.compile(dialect=connection.dialect)).split())
        for key, statement in ddl.items()
    }
    if _authority_objects(connection) != expected:
        raise ValueError("Unexpected Completeness authorities table or index definitions")
    if connection.exec_driver_sql(
        "SELECT 1 FROM main.sqlite_schema AS s, pragma_foreign_key_list(s.name) AS fk "
        "WHERE s.type = 'table' AND fk.[table] = ? COLLATE NOCASE LIMIT 1",
        (AUTHORITIES.name,),
    ).first() is not None:
        raise ValueError("Unexpected foreign key referencing Completeness authorities")


def _check_database_identity(connection, database: Path, expected: os.stat_result) -> None:
    main_path = next((
        path for _, name, path in connection.exec_driver_sql("PRAGMA database_list")
        if name == "main"
    ), None)
    current = database.lstat()
    if (
        not main_path or Path(main_path) != database or database != database.resolve()
        or not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
        or not os.path.samestat(expected, current)
    ):
        raise ValueError("SQLite database identity changed during offline rollback")


def _rollback_extension(
    engine, table, export_path: Path, *,
    database_binding: tuple[Path, os.stat_result] | None = None,
) -> bool:
    with engine.begin() as connection:
        if database_binding is not None:
            _check_database_identity(connection, *database_binding)
        _check_hash_migration_integrity(connection)
        if table.name not in _check_schema(connection):
            return False
        if table is AUTHORITIES:
            _check_authority_rollback_schema(connection)
        _export_extension(connection, table, export_path)
        if database_binding is not None:
            _check_database_identity(connection, *database_binding)
        table.drop(connection)
        _check_hash_migration_integrity(connection)
        if table is AUTHORITIES and _authority_objects(connection):
            raise ValueError("Completeness authorities table or indexes remain after rollback")
        if database_binding is not None:
            _check_database_identity(connection, *database_binding)
        return True


@protected_writer
def rollback_decisions_schema(engine, export_path: Path) -> None:
    if not _rollback_extension(engine, DECISIONS, export_path):
        raise ValueError("Completeness decisions schema is absent")


@protected_writer
def rollback_authorities_schema(
    engine, export_path: Path, *, database: Path, identity: os.stat_result,
) -> bool:
    return _rollback_extension(engine, AUTHORITIES, export_path, database_binding=(database, identity))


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
                yield engine, info
        finally:
            engine.dispose()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--migrate", action="store_true")
    mode.add_argument("--migrate-authorities", action="store_true")
    mode.add_argument("--rollback", metavar="NEW_EXPORT_JSONL", type=Path)
    mode.add_argument("--rollback-authorities", metavar="NEW_EXPORT_JSONL", type=Path)
    args = parser.parse_args(argv)
    export_name = args.rollback or args.rollback_authorities
    try:
        if export_name is not None and (export_name.parent != Path(".") or export_name.suffix != ".jsonl"):
            raise ValueError("Use a new JSONL filename in the state directory")
        with _offline_database(args.database, args.state_dir) as (engine, identity):
            if args.migrate:
                created = migrate_decisions_schema(engine)
                print("Completeness decisions created" if created else "Completeness decisions already installed")
            elif args.migrate_authorities:
                created = migrate_authority_schema(engine)
                print("Completeness authorities created" if created else "Completeness authorities already installed")
            elif args.rollback is not None:
                export = args.state_dir / args.rollback
                rollback_decisions_schema(engine, export)
                print(f"Completeness decisions removed. Export: {export}")
            else:
                export = args.state_dir / args.rollback_authorities
                removed = rollback_authorities_schema(
                    engine, export, database=args.database, identity=identity,
                )
                if removed:
                    print(f"Completeness authorities removed. Export: {export}")
                else:
                    print("Completeness authorities not installed; no export created")
    except (MaintenanceStopped, OSError, SQLAlchemyError, ValueError) as exc:
        print(f"STOP: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
