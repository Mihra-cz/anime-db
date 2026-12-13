"""Offline v9 rollback on synthetic files only."""

from contextlib import closing
import json
import os
import sqlite3
import stat

import pytest
from sqlalchemy import select

from app.completeness_decisions import AUTHORITIES, DECISIONS
from app.database import Base, make_engine
from app.models import FileHash
from app.tools import completeness_schema as tool
from app.tools.hash_catalog import _exclusive


@pytest.fixture
def offline(tmp_path):
    path = tmp_path / "anime.db"
    state = tmp_path / "state"
    state.mkdir()
    (state / "runtime.lock").touch()
    engine = make_engine(f"sqlite:///{path}")
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
        connection.exec_driver_sql("PRAGMA user_version=9")
        connection.execute(FileHash.__table__.insert().values(
            relative_path="synthetic.mkv", sha256="d" * 64, size_bytes=2, mtime_ns=3, ctime_ns=4,
        ))
    tool.migrate_decisions_schema(engine)
    tool.migrate_authority_schema(engine)
    with engine.begin() as connection:
        connection.execute(DECISIONS.insert().values(
            collection_id=1, title_id=0, episode_number=0,
            authority='{"version":1,"collection_id":1}', state="not_interested",
        ))
        connection.execute(AUTHORITIES.insert(), [
            dict(id=1, collection_id=1, title_id=60, parent_authority='{"version":1,"title":[60]}',
                 subject_key=None, subject_authority=None, reason="Ověřený rozsah", active=True),
            dict(id=2, collection_id=1, title_id=60, parent_authority='{"version":1,"title":[60]}',
                 subject_key='[299,"special",null]', subject_authority='{"files":[[834,"Episode 0"]]}',
                 reason=None, active=False),
            dict(id=3, collection_id=1, title_id=999, parent_authority='{"version":1,"title":[999]}',
                 subject_key='[300,"ova",1]', subject_authority='{"files":[[835,"Stará OVA"]]}',
                 reason=None, active=True),
        ])
    engine.dispose()
    return path, state


def rollback(offline, *, name="h2.jsonl", action="--rollback-authorities"):
    path, state = offline
    return tool.main(["--database", str(path), "--state-dir", str(state), action, name])


def snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        schema = connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
        ).fetchall()
        data = {
            name: connection.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
            for kind, name, _, _ in schema if kind == "table"
        }
    return schema, data


def test_h2_rollback_exports_all_history_and_only_removes_h2(offline):
    path, state = offline
    expected_schema, expected_data = snapshot(path)
    inode = path.stat().st_ino
    engine = make_engine(f"sqlite:///{path}")
    with engine.connect() as connection:
        persisted = [dict(row) for row in connection.execute(
            select(AUTHORITIES).order_by(AUTHORITIES.c.id)
        ).mappings()]
    engine.dispose()
    assert [row["id"] for row in persisted] == [1, 2, 3]
    assert [row["active"] for row in persisted] == [True, False, True]
    assert persisted[2]["title_id"] == 999

    assert rollback(offline) == 0
    export = state / "h2.jsonl"
    assert stat.S_IMODE(export.stat().st_mode) == 0o600
    assert [json.loads(line) for line in export.read_text(encoding="utf-8").splitlines()] == persisted
    assert path.stat().st_ino == inode
    expected_data.pop(AUTHORITIES.name)
    assert snapshot(path) == (
        [row for row in expected_schema if row[2] != AUTHORITIES.name], expected_data,
    )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (9,)
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("existing", ["file", "symlink"])
def test_h2_rollback_cannot_overwrite_a_path(offline, existing, capsys):
    path, state = offline
    target = state / "target.jsonl"
    target.write_text("unchanged", encoding="utf-8")
    export = state / "h2.jsonl"
    if existing == "symlink":
        export.symlink_to(target)
    else:
        export.write_text("unchanged", encoding="utf-8")
    before = path.read_bytes()
    assert rollback(offline) == 1
    assert "STOP:" in capsys.readouterr().out
    assert export.is_symlink() == (existing == "symlink")
    assert export.read_text(encoding="utf-8") == target.read_text(encoding="utf-8") == "unchanged"
    assert path.read_bytes() == before


def test_h2_rollback_stops_when_export_creation_is_denied(offline, monkeypatch, capsys):
    path, state = offline
    original = os.open

    def open_file(file, *args, **kwargs):
        if os.fsdecode(file).endswith("h2.jsonl"):
            raise PermissionError("synthetic export permission failure")
        return original(file, *args, **kwargs)

    before = path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(tool.os, "open", open_file)
        assert rollback(offline) == 1
    assert "STOP: synthetic export permission failure" in capsys.readouterr().out
    assert not (state / "h2.jsonl").exists()
    assert path.read_bytes() == before


def test_h2_rollback_stops_on_partial_jsonl_export(offline, monkeypatch, capsys):
    path, state = offline
    original = json.dumps

    def encode(record, *args, **kwargs):
        if record.get("id") == 2:
            raise OSError("synthetic export interrupted after first row")
        return original(record, *args, **kwargs)

    before = path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(tool.json, "dumps", encode)
        assert rollback(offline) == 1
    assert "STOP: synthetic export interrupted" in capsys.readouterr().out
    lines = (state / "h2.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["id"] for line in lines] == [1]
    assert path.read_bytes() == before


@pytest.mark.parametrize("entry_type", ["file", "directory"])
def test_h2_rollback_requires_each_sync_before_drop(offline, monkeypatch, capsys, entry_type):
    path, _ = offline
    original = os.fsync

    def fail_sync(fd):
        kind = "directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"
        if kind == entry_type:
            raise OSError(f"synthetic {kind} sync failed")
        original(fd)

    before = path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(tool.os, "fsync", fail_sync)
        assert rollback(offline) == 1
    assert f"STOP: synthetic {entry_type} sync failed" in capsys.readouterr().out
    assert path.read_bytes() == before


@pytest.mark.parametrize("damage", ["extra_table", "index_predicate", "dependent_fk", "constraint"])
def test_h2_rollback_refuses_unknown_schema_before_export(offline, damage, capsys):
    path, state = offline
    with closing(sqlite3.connect(path)) as connection, connection:
        if damage == "extra_table":
            connection.execute("CREATE TABLE unexpected_extension (item TEXT)")
        elif damage == "index_predicate":
            connection.execute("DROP INDEX ux_completeness_active_coverage")
            connection.execute(
                "CREATE UNIQUE INDEX ux_completeness_active_coverage "
                "ON completeness_authorities(subject_key) WHERE active = 0 AND subject_key IS NOT NULL"
            )
        elif damage == "dependent_fk":
            connection.execute(
                "ALTER TABLE file_hashes ADD COLUMN authority_id INTEGER "
                "REFERENCES completeness_authorities(id) ON DELETE CASCADE"
            )
            connection.execute("UPDATE file_hashes SET authority_id = 1")
        else:
            ddl = connection.execute(
                "SELECT sql FROM sqlite_schema WHERE name='completeness_authorities'"
            ).fetchone()[0]
            rows = connection.execute("SELECT * FROM completeness_authorities ORDER BY id").fetchall()
            indexes = connection.execute(
                "SELECT sql FROM sqlite_schema WHERE type='index' AND tbl_name='completeness_authorities'"
            ).fetchall()
            connection.execute("DROP TABLE completeness_authorities")
            connection.execute(ddl.replace("active IN (0, 1)", "active IN (0, 1, 2)"))
            connection.executemany("INSERT INTO completeness_authorities VALUES (?,?,?,?,?,?,?,?)", rows)
            for (index,) in indexes:
                connection.execute(index)
    before = path.read_bytes()
    assert rollback(offline) == 1
    assert "STOP:" in capsys.readouterr().out
    assert not (state / "h2.jsonl").exists()
    assert path.read_bytes() == before


def test_h2_rollback_without_h2_is_an_explicit_no_op(offline, capsys):
    path, state = offline
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("DROP TABLE completeness_authorities")
    before = path.read_bytes()
    assert rollback(offline) == 0
    assert "not installed" in capsys.readouterr().out
    assert not (state / "h2.jsonl").exists()
    assert path.read_bytes() == before


@pytest.mark.parametrize("damage", ["integrity", "version"])
def test_h2_rollback_requires_healthy_v9_before_export(offline, damage, capsys):
    path, state = offline
    with closing(sqlite3.connect(path)) as connection, connection:
        if damage == "integrity":
            connection.execute("PRAGMA ignore_check_constraints=ON")
            connection.execute("UPDATE completeness_authorities SET active=7 WHERE id=2")
        else:
            connection.execute("PRAGMA user_version=8")
    before = path.read_bytes()
    assert rollback(offline) == 1
    assert ("integrity" if damage == "integrity" else "SQLite v9") in capsys.readouterr().out
    assert not (state / "h2.jsonl").exists()
    assert path.read_bytes() == before


def test_h2_rollback_undoes_drop_if_postcheck_fails(offline, monkeypatch, capsys):
    path, state = offline
    original = tool._check_hash_migration_integrity

    def check(connection):
        original(connection)
        installed = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_schema WHERE name='completeness_authorities'"
        ).first()
        if installed is None:
            raise ValueError("synthetic post-drop integrity failure")

    before = snapshot(path)
    monkeypatch.setattr(tool, "_check_hash_migration_integrity", check)
    assert rollback(offline) == 1
    assert "STOP: synthetic post-drop integrity failure" in capsys.readouterr().out
    assert len((state / "h2.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    assert snapshot(path) == before


@pytest.mark.parametrize("lock", ["runtime.lock", "hash-catalog.lock"])
def test_h2_rollback_refuses_writer_or_worker_lock(offline, lock, capsys):
    path, state = offline
    before = path.read_bytes()
    with _exclusive(state / lock):
        assert rollback(offline) == 1
    assert "STOP:" in capsys.readouterr().out
    assert not (state / "h2.jsonl").exists()
    assert path.read_bytes() == before


def test_h2_rollback_refuses_untrusted_execution_guard(offline, capsys):
    path, state = offline
    path.with_name(path.name + ".execution-guard.json").write_text("{}", encoding="utf-8")
    before = path.read_bytes()
    assert rollback(offline) == 1
    assert "guard" in capsys.readouterr().out.lower()
    assert not (state / "h2.jsonl").exists()
    assert path.read_bytes() == before


def test_h2_rollback_checks_database_identity_again_before_drop(offline, monkeypatch, capsys):
    path, _ = offline
    original = os.fsync
    before = path.read_bytes()
    moved = path.with_name("displaced.db")

    def change_identity(fd):
        original(fd)
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            path.rename(moved)
            path.write_bytes(before)

    with monkeypatch.context() as patch:
        patch.setattr(tool.os, "fsync", change_identity)
        assert rollback(offline) == 1
    assert "identity" in capsys.readouterr().out
    assert moved.read_bytes() == path.read_bytes() == before


def test_d2_rollback_keeps_h2_history_and_file_hashes(offline):
    path, state = offline
    schema, data = snapshot(path)
    assert rollback(offline, action="--rollback", name="d2.jsonl") == 0
    assert json.loads((state / "d2.jsonl").read_text(encoding="utf-8"))["authority"] == {
        "version": 1, "collection_id": 1,
    }
    data.pop(DECISIONS.name)
    assert snapshot(path) == ([row for row in schema if row[2] != DECISIONS.name], data)


def test_h2_rollback_refuses_an_active_sqlite_transaction(offline, capsys):
    path, state = offline
    before = snapshot(path)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("UPDATE completeness_authorities SET reason = 'Open transaction' WHERE id = 1")
        assert rollback(offline) == 1
        assert "SQLite sidecars require offline diagnosis" in capsys.readouterr().out
        writer.rollback()
    assert not (state / "h2.jsonl").exists()
    assert snapshot(path) == before
