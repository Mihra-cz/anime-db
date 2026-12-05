from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from threading import Event

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.completeness_decisions import DECISIONS
from app.config import Settings
from app.database import Base, make_engine, make_session_factory
from app.main import create_app
from app.models import FileHash
from app.tools.completeness_schema import main, migrate_decisions_schema, rollback_decisions_schema
from app.tools import hash_catalog
from app.tools.hash_catalog import _exclusive
from test_completeness import add_video, make_title
from test_nexus_first_run import load_first_run, snapshot


def contents(engine):
    with engine.connect() as connection:
        return {
            table.name: connection.execute(select(table)).all()
            for table in Base.metadata.sorted_tables
        }


def test_offline_migration_preserves_v9_f2_and_exports_before_rollback(tmp_path, monkeypatch):
    data = tmp_path / "data"
    state = tmp_path / "state"
    media = tmp_path / "media"
    for folder in (data, state, media):
        folder.mkdir()
    first_run = load_first_run()
    first_run.provision(data, state)
    with first_run.runtime_database(data, state) as url:
        engine = make_engine(url)
        sessions = make_session_factory(engine)
        with sessions.begin() as session:
            title = make_title(session, expected=2)
            video = add_video(title, "01.mkv", 1, manual_hardsub_cs=True)
            session.add(video)
            session.flush()
            title_id = title.id
            filename = video.relative_path
            session.add(FileHash(relative_path="old.mkv", sha256="a" * 64, size_bytes=2,
                                 mtime_ns=10, ctime_ns=11))
        live = data / "anime.db"
        assert main(["--database", str(live), "--state-dir", str(state), "--migrate"]) == 1

    settings = Settings(
        anime_path=media, database_url=url, metadata_download_artwork=False,
        metadata_artwork_directory=tmp_path / "artwork",
    )
    inode = live.stat().st_ino
    before = contents(engine)
    evidence = snapshot(state)
    with TestClient(create_app(settings)) as client:
        assert client.get("/completeness").context["decisions_installed"] is False
    assert contents(engine) == before

    args = ["--database", str(live), "--state-dir", str(state)]
    with _exclusive(state / "hash-catalog.lock"):
        assert main([*args, "--migrate"]) == 1
    assert main([*args, "--migrate"]) == 0
    assert migrate_decisions_schema(engine) is False
    assert live.stat().st_ino == inode
    assert contents(engine) == before
    for name in ("ready.json", "provisioned.json", "initializing.json"):
        assert snapshot(state)[name] == evidence[name]

    with first_run.runtime_database(data, state):
        with TestClient(create_app(settings)) as client:
            path = f"/completeness/titles/{title_id}/episodes"
            row = client.get(path).context["row"]
            target = media / filename
            target.parent.mkdir(parents=True)
            target.write_bytes(b"synthetic F2 evidence")
            hashing = Event()
            resume = Event()
            original_digest = hash_catalog._digest

            def concurrent_digest(*args):
                hashing.set()
                assert resume.wait(10), "UI decision did not finish during the F2 run"
                return original_digest(*args)

            monkeypatch.setattr(hash_catalog, "_digest", concurrent_digest)
            with ThreadPoolExecutor() as pool:
                worker = pool.submit(hash_catalog.run_batch, engine, media, state)
                try:
                    assert hashing.wait(10), "The F2 worker did not reach the synthetic file"
                    assert client.post(path, data={
                        "number": 2, "authority": row.authority, "state": "seeking",
                    }, follow_redirects=False).status_code == 303
                finally:
                    resume.set()
                assert worker.result(timeout=10).hashed == 1
            assert client.get(path).context["decisions"] == {2: "seeking"}

    after_hash = contents(engine)
    assert any(row.sha256 == "a" * 64 for row in after_hash["file_hashes"])
    assert len(after_hash["file_hashes"]) == 2

    export = state / "d2.jsonl"
    export.write_text("existing export")
    assert main([*args, "--rollback", export.name]) == 1
    assert export.read_text() == "existing export"
    with engine.connect() as connection:
        assert connection.scalar(select(DECISIONS.c.state)) == "seeking"
    assert main([*args, "--rollback", "d2-checked.jsonl"]) == 0
    record = json.loads((state / "d2-checked.jsonl").read_text())
    assert record["state"] == "seeking" and record["episode_number"] == 2
    assert record["authority"]["external_id"] == "Synthetic-2-None"
    assert contents(engine) == after_hash
    assert live.stat().st_ino == inode
    with first_run.runtime_database(data, state):
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA user_version").scalar() == 9
            assert connection.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").first() is None
            assert not connection.exec_driver_sql(
                "SELECT 1 FROM sqlite_schema WHERE name='completeness_decisions'"
            ).first()


def test_export_failure_rolls_back_table_drop(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'anime.db'}")
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
        connection.exec_driver_sql("PRAGMA user_version=9")
    migrate_decisions_schema(engine)
    with engine.begin() as connection:
        connection.execute(DECISIONS.insert().values(
            collection_id=1, title_id=0, episode_number=0, authority='{"version":1}',
            state="not_interested",
        ))

    def fail(_fd):
        raise OSError("simulated disk failure")

    monkeypatch.setattr("app.tools.completeness_schema.os.fsync", fail)
    with pytest.raises(OSError, match="simulated disk failure"):
        rollback_decisions_schema(engine, tmp_path / "failed.jsonl")
    with engine.connect() as connection:
        assert connection.scalar(select(DECISIONS.c.state)) == "not_interested"


def test_first_run_rejects_malformed_decision_table(tmp_path):
    data, state = tmp_path / "data", tmp_path / "state"
    data.mkdir()
    state.mkdir()
    first_run = load_first_run()
    first_run.provision(data, state)
    with first_run.runtime_database(data, state) as url:
        engine = make_engine(url)
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE completeness_decisions (broken TEXT)")
        engine.dispose()
    before = snapshot(data)
    with pytest.raises(first_run.FirstRunError, match="Completeness decisions schema"):
        with first_run.runtime_database(data, state):
            pytest.fail("Malformed decision schema admitted")
    assert snapshot(data) == before


def _sequence_case(tmp_path, monkeypatch, schema):
    import test_v6_execution_sequence as e7

    real = e7.prepare_database

    def prepare(owner):
        result = real(owner)
        engine = make_engine(f"sqlite:///{result[-1]}")
        with engine.begin() as connection:
            connection.execute(FileHash.__table__.insert().values(
                relative_path="hashed.mkv", sha256="b" * 64, size_bytes=3, mtime_ns=4, ctime_ns=5))
            if schema in {"d2", "d2-runtime-ddl"}:
                DECISIONS.create(connection)
                connection.execute(DECISIONS.insert(), [
                    dict(collection_id=1, title_id=0, episode_number=0,
                         authority='{"version":1}', state="not_interested"),
                    dict(collection_id=1, title_id=2, episode_number=7,
                         authority='{"version":1}', state="seeking"),
                ])
            elif schema == "malformed-d2":
                connection.exec_driver_sql("CREATE TABLE completeness_decisions (broken TEXT)")
            elif schema == "unknown":
                connection.exec_driver_sql("CREATE TABLE unexpected_extension (value TEXT)")
        engine.dispose()
        return result

    monkeypatch.setattr(e7, "prepare_database", prepare)
    return e7


def _d2_rows(path):
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
        if not connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='completeness_decisions'"
        ).fetchone():
            return None
        return connection.execute("SELECT * FROM completeness_decisions ORDER BY 1, 2, 3, 4").fetchall()


@pytest.mark.parametrize("schema", ["f2", "d2"])
def test_e7_sequence_accepts_f2_and_d2_schema_without_touching_extensions(tmp_path, monkeypatch, schema):
    e7 = _sequence_case(tmp_path, monkeypatch, schema)
    with e7.api().ScratchManifestExecution.create(tmp_path) as owner:
        manifest, path = e7.prepare_sequence(owner)
        rows, decisions = e7.database_rows(path), _d2_rows(path)
        assert len(rows["file_hashes"]) == 1
        assert (decisions is None) == (schema == "f2")
        result = e7.run((owner, manifest, path, e7.ScratchMaintenance(path, owner.root)))
        assert [r.outcome for r in result] == ["COMPLETE"] * len(manifest.payload.actions)
        after = e7.database_rows(path)
        assert after["file_hashes"] == rows["file_hashes"]
        assert after == e7.project(rows, manifest.payload.actions, manifest.payload.locator_patches)
        assert _d2_rows(path) == decisions


@pytest.mark.parametrize("schema", ["malformed-d2", "unknown"])
def test_e7_sequence_refuses_unexpected_tables_before_any_move(tmp_path, monkeypatch, schema):
    e7 = _sequence_case(tmp_path, monkeypatch, schema)
    with e7.api().ScratchManifestExecution.create(tmp_path) as owner:
        manifest, path = e7.prepare_sequence(owner)
        rows = e7.database_rows(path)
        with pytest.raises(e7.stops.ScratchCoordinationStopped, match="known scratch application schema"):
            e7.run((owner, manifest, path, e7.ScratchMaintenance(path, owner.root)))
        assert e7.database_rows(path) == rows
        for action in manifest.payload.actions:
            assert (owner.root / action.source).is_file()
            if action.action == "MOVE":
                assert not (owner.root / action.target).exists()


def test_e7_sequence_with_d2_still_stops_on_schema_change_during_execution(tmp_path, monkeypatch):
    e7 = _sequence_case(tmp_path, monkeypatch, "d2-runtime-ddl")
    with e7.api().ScratchManifestExecution.create(tmp_path) as owner:
        manifest, path = e7.prepare_sequence(owner)
        rows, decisions = e7.database_rows(path), _d2_rows(path)
        middle = next(i for i, a in enumerate(manifest.payload.actions)
                      if a.action == "MOVE" and a.object_id != 100)
        apply = e7.database._ScratchSequenceDatabase._apply

        def unapproved_ddl(db, index):
            if index == middle:
                db._connection.set_authorizer(None)
                db._connection.execute("CREATE TABLE unexpected_extension (value TEXT)")
                db._connection.set_authorizer(db._authorize_sql)
            return apply(db, index)

        monkeypatch.setattr(e7.database._ScratchSequenceDatabase, "_apply", unapproved_ddl)
        with pytest.raises(e7.stops.ScratchCoordinationStopped) as error:
            e7.run((owner, manifest, path, e7.ScratchMaintenance(path, owner.root)))
        assert error.value.action_index == middle
        assert e7.database_rows(path) == e7.project(
            rows, manifest.payload.actions[:middle], manifest.payload.locator_patches)
        assert _d2_rows(path) == decisions
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
            assert not connection.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='unexpected_extension'").fetchone()
        assert not any((owner.root / a.target).exists()
                       for a in manifest.payload.actions[middle + 1:] if a.action == "MOVE")
