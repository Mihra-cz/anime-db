import os
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import select

from app.database import Base, make_engine, make_session_factory
from app import models
from app.scanner.service import iter_external_subtitles
from test_v6_p2c_execution_guard import small_case  # pytest fixture


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    db = tmp_path / "anime.db"
    engine = make_engine(f"sqlite:///{db}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA user_version=9")
    yield root, db, engine, make_session_factory(engine)
    engine.dispose()


def add_video(session, path):
    session.add(models.Video(relative_path=path, filename=path, root_folder=".",
                             size=0, mtime_ns=0))


def run(library, tmp_path, **options):
    from app.tools.hash_catalog import run_batch
    root, _, engine, _ = library
    return run_batch(engine, root, tmp_path, **options)


def hashes(library):
    with sqlite3.connect(library[1]) as conn:
        return dict(conn.execute("SELECT relative_path, sha256 FROM file_hashes"))


def test_catalog_uses_all_three_sources_and_does_not_open_completed_files(library, tmp_path, monkeypatch):
    from app.tools import hash_catalog
    root, _, _, sessions = library
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
        add_video(session, "IMPORT/staged.mkv")
        session.add(models.ExternalSubtitle(relative_path="linked.srt", codec="srt",
                                            manual_language="cs", rejected_video_ids_json="[12]"))
        session.add(models.UnresolvedExternalSubtitle(
            relative_path="linked.srt", filename="linked.srt", extension=".srt"))
        for path, status in [("unresolved.ass", "unresolved"), ("rejected.vtt", "confirmed_no_match")]:
            session.add(models.UnresolvedExternalSubtitle(
                relative_path=path, filename=path, extension=".ass", status=status,
                rejected_video_ids_json="[13]"))
    (root / "IMPORT").mkdir()
    paths = {"movie.mkv", "linked.srt", "unresolved.ass", "rejected.vtt"}
    for path in paths | {"unlisted.mkv", "cover.jpg", "IMPORT/staged.mkv"}:
        (root / path).write_bytes(b"abc")
    assert run(library, tmp_path).hashed == 4
    digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert hashes(library) == dict.fromkeys(paths, digest)

    def unexpected_open(*args):
        pytest.fail("A completed path was opened again")

    monkeypatch.setattr(hash_catalog, "_open_file", unexpected_open)
    assert run(library, tmp_path).hashed == 0
    with sessions() as session:
        linked = session.scalar(select(models.ExternalSubtitle))
        rejected = session.scalar(select(models.UnresolvedExternalSubtitle)
                                  .where(models.UnresolvedExternalSubtitle.status == "confirmed_no_match"))
        assert (linked.manual_language, linked.rejected_video_ids_json) == ("cs", "[12]")
        assert rejected.rejected_video_ids_json == "[13]"


def test_replacement_during_first_read_is_discarded_and_retried(library, tmp_path, monkeypatch):
    from app.tools import hash_catalog
    root, _, _, sessions = library
    target = root / "movie.mkv"
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    target.write_bytes(b"abc")
    real_read = os.read

    def replace_during_read(fd, size):
        data = real_read(fd, size)
        if data and not (root / "old").exists():
            target.rename(root / "old")
            target.write_bytes(b"replacement")
        return data

    with monkeypatch.context() as patch:
        patch.setattr(hash_catalog.os, "read", replace_during_read)
        assert run(library, tmp_path).hashed == 0
    assert hashes(library) == {}
    assert run(library, tmp_path).hashed == 1
    assert hashes(library)["movie.mkv"] == "95713e9cbdd1dfcb2d4080c2537f418d43ca0da25f0d7d6631f4f7c97b89dc47"


def test_interrupt_keeps_only_committed_files_and_restarts(library, tmp_path, monkeypatch):
    from threading import Event
    from app.tools import hash_catalog
    root, _, _, sessions = library
    with sessions.begin() as session:
        for path in ("a.mkv", "b.mkv", "c.mkv"):
            add_video(session, path)
            (root / path).write_bytes(path.encode())
    real_read = os.read
    stop = Event()

    def interrupt_second(fd, size):
        data = real_read(fd, size)
        if data == b"b.mkv":
            assert "a.mkv" in hashes(library)
            stop.set()
        return data

    with monkeypatch.context() as patch:
        patch.setattr(hash_catalog.os, "read", interrupt_second)
        assert run(library, tmp_path, stop=stop).hashed == 1
    assert set(hashes(library)) == {"a.mkv"}
    assert run(library, tmp_path).hashed == 2
    assert set(hashes(library)) == {"a.mkv", "b.mkv", "c.mkv"}


def test_missing_symlink_and_symlinked_parent_are_skipped(library, tmp_path):
    root, _, _, sessions = library
    (tmp_path / "outside.mkv").write_bytes(b"outside")
    (root / "link.mkv").symlink_to(tmp_path / "outside.mkv")
    (root / "linked-dir").symlink_to(tmp_path, target_is_directory=True)
    (root / "yes.mkv").write_bytes(b"abc")
    with sessions.begin() as session:
        for path in ("missing.mkv", "link.mkv", "linked-dir/outside.mkv", "yes.mkv"):
            add_video(session, path)
    result = run(library, tmp_path)
    assert (result.hashed, result.unavailable) == (1, 3)
    assert set(hashes(library)) == {"yes.mkv"}


def test_vobsub_discovery_only_admits_an_unambiguous_pair(tmp_path):
    for name in ("episode.idx", "episode.SUB", "lone.idx", "other.sub", "ambig.idx",
                 "AMBIG.idx", "ambig.sub", "plain.srt"):
        (tmp_path / name).touch()
    assert {p.name for p in iter_external_subtitles(tmp_path)} == {
        "episode.idx", "episode.SUB", "plain.srt"}


def test_vobsub_pair_is_catalogued_and_hashed_without_detecting_binary_language(
    library, tmp_path, monkeypatch,
):
    from app.scanner import service
    root, _, _, sessions = library
    for name in ("movie.idx", "movie.sub"):
        (root / name).write_bytes(b"abc")
    for path in ("movie.mkv",):
        (root / path).write_bytes(b"abc")
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    monkeypatch.setattr(service, "read_and_detect",
                        lambda path: pytest.fail(f"VobSub sent to text detector: {path}"))
    with sessions.begin() as session:
        service._sync_external_subtitles(session, root, list(session.scalars(select(models.Video))))
    with sessions() as session:
        assert {row.relative_path for row in session.scalars(select(models.ExternalSubtitle))} == {
            "movie.idx", "movie.sub"}
        assert len(list(session.scalars(select(models.ExternalSubtitleCompatibility)))) == 2
    assert run(library, tmp_path).hashed == 3
    assert set(hashes(library)) == {"movie.idx", "movie.sub", "movie.mkv"}


def test_media_removed_from_inventory_mid_read_is_not_published(library, tmp_path, monkeypatch):
    from app.tools import hash_catalog
    root, _, _, sessions = library
    (root / "movie.mkv").write_bytes(b"abc")
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    real_read = os.read

    def uncatalog_during_read(fd, size):
        data = real_read(fd, size)
        if data:
            with sessions.begin() as session:
                session.delete(session.scalar(select(models.Video)))
        return data

    monkeypatch.setattr(hash_catalog.os, "read", uncatalog_during_read)
    assert run(library, tmp_path).changed == 1
    assert hashes(library) == {}


def test_cli_runs_on_existing_db_and_leaves_a_missing_db_absent(library, tmp_path, monkeypatch):
    from app.tools.hash_catalog import main
    root, db, _, sessions = library
    (root / "movie.mkv").write_bytes(b"abc")
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.setenv("ANIME_PATH", str(root))
    monkeypatch.setenv("REQUIRE_MOUNT", "false")
    monkeypatch.setattr("signal.signal", lambda *_: None)
    assert main(["--once"]) == 0
    assert set(hashes(library)) == {"movie.mkv"}
    missing = tmp_path / "missing.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{missing}")
    assert main(["--once"]) == 1
    assert not missing.exists()


def test_completed_hash_and_metadata_are_preserved_while_new_paths_are_hashed(library, tmp_path):
    root, _, engine, sessions = library
    target = root / "z.mkv"
    with sessions.begin() as session:
        add_video(session, "z.mkv")
    target.write_bytes(b"abc")
    assert run(library, tmp_path, max_candidates=1).hashed == 1
    stored = select(models.FileHash.__table__).where(models.FileHash.relative_path == "z.mkv")
    with engine.connect() as connection:
        before = connection.execute(stored).one()

    target.write_bytes(b"different contents")
    os.utime(target, ns=(before.mtime_ns, before.mtime_ns + 1_000_000_000))
    (root / "a.mkv").write_bytes(b"def")
    with sessions.begin() as session:
        add_video(session, "a.mkv")

    assert run(library, tmp_path, max_candidates=1).hashed == 1
    assert hashes(library)["a.mkv"] == "cb8379ac2098aa165029e3938a51da0bcecfc008fd6795f401178647f96c5b34"
    assert run(library, tmp_path, max_candidates=1).hashed == 0
    with engine.connect() as connection:
        assert connection.execute(stored).one() == before


def test_a_result_published_during_the_read_is_not_overwritten(library, tmp_path, monkeypatch):
    from app.tools import hash_catalog

    root, _, _, sessions = library
    (root / "movie.mkv").write_bytes(b"abc")
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    real_read = os.read
    earlier_digest = "a" * 64

    def publish_during_read(fd, size):
        data = real_read(fd, size)
        if data:
            with sessions.begin() as session:
                session.add(models.FileHash(relative_path="movie.mkv", sha256=earlier_digest,
                                            size_bytes=1, mtime_ns=1, ctime_ns=1))
        return data

    monkeypatch.setattr(hash_catalog.os, "read", publish_during_read)
    assert run(library, tmp_path).hashed == 0
    assert hashes(library) == {"movie.mkv": earlier_digest}


def test_unavailable_library_stops_without_a_hash(library, tmp_path):
    from app.scanner.service import LibraryUnavailableError

    root, _, _, sessions = library
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    root.rmdir()
    with pytest.raises(LibraryUnavailableError):
        run(library, tmp_path)
    assert hashes(library) == {}


@pytest.fixture
def catalog_cli(library, monkeypatch):
    from app.tools.hash_catalog import main

    root, db, _, _ = library
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.setenv("ANIME_PATH", str(root))
    monkeypatch.setenv("REQUIRE_MOUNT", "false")
    return main


@pytest.fixture
def catalog_manifest(library, monkeypatch):
    from contextlib import contextmanager

    from app import target_execution_guard as guard
    from app.tools import hash_catalog

    root, db, _, _ = library
    manifest = "a" * 64

    @contextmanager
    def normal(database):
        assert database == db
        yield guard.NormalOperation(manifest), None, None, b""

    def readonly_media(path, require_mount):
        assert path == root and require_mount is True

    monkeypatch.setattr(hash_catalog, "_guard_state", normal)
    monkeypatch.setattr(hash_catalog, "_assert_library", readonly_media)
    return manifest


@pytest.mark.parametrize("coverage", ["empty", "new", "partial", "complete"])
def test_lifecycle_check_reports_shared_coverage_without_writes(
    catalog_cli, catalog_manifest, library, capsys, coverage,
):
    root, db, _, sessions = library
    with sessions.begin() as session:
        add_video(session, "../unsafe.mkv")
        add_video(session, "IMPORT/staged.mkv")
        add_video(session, "bad\x00name.mkv")
        if coverage != "empty":
            add_video(session, "movie.mkv")
            session.add(models.UnresolvedExternalSubtitle(
                relative_path="movie.srt", filename="movie.srt", extension=".srt",
            ))
        if coverage in {"partial", "complete"}:
            session.add(models.FileHash(
                relative_path="movie.mkv", sha256="d" * 64, size_bytes=1, mtime_ns=1,
            ))
        if coverage == "complete":
            session.add(models.FileHash(
                relative_path="movie.srt", sha256="e" * 64, size_bytes=1, mtime_ns=1,
            ))

    before = db.read_bytes()
    assert catalog_cli(["--lifecycle-check", catalog_manifest]) == 0
    expected = "true" if coverage in {"empty", "complete"} else "false"
    assert capsys.readouterr().out == f'{{"complete":{expected}}}\n'
    assert db.read_bytes() == before
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("schema_sql", [
    "DROP TABLE file_hashes",
    "DROP INDEX ix_file_hashes_sha256_size",
    """INSERT INTO external_subtitle_compatibilities
       (external_subtitle_id, video_id, status, match_method)
       VALUES (999, 999, 'automatic_match', 'filename')""",
])
def test_lifecycle_check_rejects_missing_schema_or_invalid_database(
    catalog_cli, catalog_manifest, library, capsys, schema_sql,
):
    with sqlite3.connect(library[1]) as connection:
        connection.execute(schema_sql)
    assert catalog_cli(["--lifecycle-check", catalog_manifest]) == 1
    assert capsys.readouterr().out == ""


def test_lifecycle_check_rejects_wrong_manifest(catalog_cli, catalog_manifest, capsys):
    assert catalog_cli(["--lifecycle-check", "b" * 64]) == 1
    assert capsys.readouterr().out == ""


def test_lifecycle_check_rejects_missing_guard(catalog_cli, monkeypatch, capsys):
    from app.tools import hash_catalog

    monkeypatch.setattr(hash_catalog, "_assert_library", lambda *_args, **_kwargs: None)
    assert catalog_cli(["--lifecycle-check", "a" * 64]) == 1
    assert capsys.readouterr().out == ""


def test_lifecycle_batch_signals_only_after_last_eligible_path(catalog_cli, library):
    root, _, _, sessions = library
    with sessions.begin() as session:
        for path in ("a.mkv", "b.mkv"):
            add_video(session, path)
            (root / path).write_bytes(path.encode())
        add_video(session, "broken/../invalid.mkv")
        add_video(session, "IMPORT/staged.mkv")

    args = ["--once", "--lifecycle-exit", "--max-videos", "1"]
    assert catalog_cli(args) == 0
    first_batch = hashes(library)
    assert set(first_batch) == {"a.mkv"}
    assert catalog_cli(args) == 3
    assert set(hashes(library)) == {"a.mkv", "b.mkv"}
    assert hashes(library)["a.mkv"] == first_batch["a.mkv"]
    assert catalog_cli(["--once"]) == 0


def test_lifecycle_batch_does_not_signal_with_unavailable_eligible_path(catalog_cli, library):
    with library[3].begin() as session:
        add_video(session, "missing.mkv")
    assert catalog_cli(["--once", "--lifecycle-exit"]) == 0
    assert hashes(library) == {}


def test_lifecycle_batch_does_not_signal_if_catalogue_changes_during_read(catalog_cli, library, monkeypatch):
    from app.tools import hash_catalog

    root, _, _, sessions = library
    (root / "movie.mkv").write_bytes(b"abc")
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
    read = os.read

    def uncatalog_during_read(fd, size):
        data = read(fd, size)
        if data:
            with sessions.begin() as session:
                session.delete(session.scalar(select(models.Video)))
        return data

    monkeypatch.setattr(hash_catalog.os, "read", uncatalog_during_read)
    assert catalog_cli(["--once", "--lifecycle-exit"]) == 0
    assert hashes(library) == {}


def test_lifecycle_batch_does_not_signal_after_interruption(catalog_cli, library, monkeypatch):
    from app.tools import hash_catalog

    run_batch = hash_catalog.run_batch
    signal_handlers = {}

    def interrupt(*args, **kwargs):
        signal_handlers[hash_catalog.signal.SIGTERM](None, None)
        return run_batch(*args, **kwargs)

    monkeypatch.setattr(hash_catalog, "run_batch", interrupt)
    monkeypatch.setattr(hash_catalog.signal, "signal", signal_handlers.__setitem__)
    assert catalog_cli(["--once", "--lifecycle-exit"]) == 0
    assert hashes(library) == {}


def test_lifecycle_batch_does_not_signal_when_sqlite_is_busy(catalog_cli, library):
    with sqlite3.connect(library[1]) as connection:
        connection.execute("BEGIN EXCLUSIVE")
        assert catalog_cli(["--once", "--lifecycle-exit"]) == 0



def test_lifecycle_check_supports_optional_completeness_extension(
    catalog_cli, catalog_manifest, library, capsys,
):
    from app.completeness_decisions import DECISIONS

    with library[2].begin() as connection:
        DECISIONS.create(connection)
    assert catalog_cli(["--lifecycle-check", catalog_manifest]) == 0
    assert capsys.readouterr().out == '{"complete":true}\n'


@pytest.fixture
def isolated_guard_case(tmp_path, monkeypatch, request):
    from app import maintenance, target_execution_filesystem, target_execution_mounts

    # Keep the scratch filesystem operations real while isolating the fixture
    # from unrelated host mounts that appear and disappear during CI.
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        mount_id = target_execution_mounts._mount_id(fd)
    finally:
        os.close(fd)
    mount_line = next(line for line in Path("/proc/self/mountinfo").read_text().splitlines()
                      if line.split()[0] == str(mount_id))
    scratch_mounts = target_execution_mounts._parse_mounts(mount_line)
    monkeypatch.setattr(target_execution_filesystem, "_read_mounts", lambda: scratch_mounts)
    monkeypatch.setattr(maintenance, "_read_mounts", lambda: scratch_mounts)
    return request.getfixturevalue("small_case")


def test_lifecycle_check_accepts_the_exact_completed_e7_guard(isolated_guard_case, monkeypatch, capsys):
    from app.maintenance import ScratchMaintenance
    from app.target_execution_guard import complete_reorganization
    from app.tools import hash_catalog

    owner, db, manifest = isolated_guard_case
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.setenv("ANIME_PATH", str(owner.root))
    monkeypatch.setattr(hash_catalog, "_assert_library", lambda *_args, **_kwargs: None)

    args = ["--lifecycle-check", manifest.manifest_id]
    assert hash_catalog.main(args) == 1
    with ScratchMaintenance(db, owner.root).maintenance() as lease:
        owner.execute(manifest, maintenance_owner=lease, resume_scanning=True)
    assert hash_catalog.main(args) == 1
    assert capsys.readouterr().out == ""

    engine = make_engine(f"sqlite:///{db}")
    try:
        complete_reorganization(engine, owner.root)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA user_version=9")
    finally:
        engine.dispose()

    before = db.read_bytes()
    assert hash_catalog.main(args) == 0
    assert capsys.readouterr().out == '{"complete":false}\n'
    assert hash_catalog.main(["--lifecycle-check", "0" * 64]) == 1
    assert capsys.readouterr().out == ""
    assert db.read_bytes() == before


def test_lifecycle_check_recognizes_full_catalog_at_nexus_scale(
    catalog_cli, catalog_manifest, library, capsys,
):
    _, _, engine, _ = library
    videos = [
        {"relative_path": f"video/{index}.mkv", "filename": f"{index}.mkv",
         "root_folder": "video", "size": 1, "mtime_ns": 1}
        for index in range(3095)
    ]
    subtitles = [
        {"relative_path": f"subs/{index}.srt", "codec": "srt"}
        for index in range(2642)
    ]
    with engine.begin() as connection:
        connection.execute(models.Video.__table__.insert(), videos)
        connection.execute(models.ExternalSubtitle.__table__.insert(), subtitles)
        connection.execute(models.FileHash.__table__.insert(), [
            {"relative_path": row["relative_path"], "sha256": f"{index:064x}",
             "size_bytes": 1, "mtime_ns": 1}
            for index, row in enumerate(videos + subtitles)
        ])

    assert catalog_cli(["--lifecycle-check", catalog_manifest]) == 0
    assert capsys.readouterr().out == '{"complete":true}\n'
    assert len(hashes(library)) == 5737


def test_lifecycle_check_reads_f1_migrated_schema_in_one_snapshot(
    catalog_cli, catalog_manifest, library, monkeypatch, capsys,
):
    from app.migrations import migrate_hash_catalog_schema
    from app.tools import hash_catalog

    _, db, engine, _ = library
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE file_hashes")
    assert migrate_hash_catalog_schema(engine)
    before = db.read_bytes()
    validate_schema = hash_catalog._validate_catalog_schema

    def validate_inside_snapshot(connection):
        assert connection.connection.dbapi_connection.in_transaction
        validate_schema(connection)

    monkeypatch.setattr(hash_catalog, "_validate_catalog_schema", validate_inside_snapshot)
    assert catalog_cli(["--lifecycle-check", catalog_manifest]) == 0
    assert capsys.readouterr().out == '{"complete":true}\n'
    assert db.read_bytes() == before


@pytest.mark.parametrize(("current_manifest", "expected"), [
    ("a" * 64, 3),
    ("b" * 64, 1),
    (None, 1),
])
def test_managed_batch_requires_the_expected_current_normal_guard(
    catalog_cli, library, monkeypatch, current_manifest, expected,
):
    from contextlib import contextmanager

    from app.target_execution_guard import NormalOperation
    from app.tools import hash_catalog

    _, db, _, sessions = library
    with sessions.begin() as session:
        add_video(session, "movie.mkv")
        session.add(models.FileHash(
            relative_path="movie.mkv", sha256="d" * 64, size_bytes=1, mtime_ns=1,
        ))

    @contextmanager
    def admission(*_args):
        yield NormalOperation(current_manifest) if current_manifest else None

    def unexpected_open(*_args):
        pytest.fail("A managed batch read an already catalogued file")

    monkeypatch.setattr(hash_catalog, "ordinary_scan_admission", admission)
    monkeypatch.setattr(hash_catalog, "_open_file", unexpected_open)
    cursor = db.parent / "hash-catalog-cursors.json"
    assert catalog_cli(["--once", "--lifecycle-exit", "--lifecycle-manifest", "a" * 64]) == expected
    assert cursor.exists() is (expected == 3)
    assert hashes(library) == {"movie.mkv": "d" * 64}


@pytest.mark.parametrize("args", [
    ["--once", "--lifecycle-manifest", "a" * 64],
    ["--once", "--lifecycle-exit", "--lifecycle-manifest", "A" * 64],
    ["--once", "--lifecycle-exit", "--lifecycle-manifest", ""],
])
def test_managed_batch_rejects_noncanonical_manifest_or_mode(catalog_cli, library, args):
    with pytest.raises(SystemExit) as exc:
        catalog_cli(args)
    assert exc.value.code == 2
    assert not (library[1].parent / "hash-catalog-cursors.json").exists()


def test_completed_production_shaped_catalog_is_not_reread_or_rehashed(catalog_cli, library, monkeypatch):
    from app.tools import hash_catalog

    _, db, engine, sessions = library
    videos = [{"relative_path": f"video/{index}.mkv", "filename": f"{index}.mkv",
               "root_folder": "video", "size": 1, "mtime_ns": 1} for index in range(3095)]
    subtitles = [{"relative_path": f"subs/{index}.srt", "codec": "srt"} for index in range(2641)]
    with engine.begin() as connection:
        connection.execute(models.Video.__table__.insert(), videos)
        connection.execute(models.ExternalSubtitle.__table__.insert(), subtitles)
    with sessions.begin() as session:
        # One locator in both subtitle sources is one eligible path, not two.
        session.add(models.ExternalSubtitle(relative_path="subs/shared.srt", codec="srt"))
        session.add(models.UnresolvedExternalSubtitle(
            relative_path="subs/shared.srt", filename="shared.srt", extension=".srt"))
        add_video(session, "IMPORT/staged.mkv")
        add_video(session, "broken/../invalid.mkv")
    eligible = [row["relative_path"] for row in videos + subtitles] + ["subs/shared.srt"]
    with engine.begin() as connection:
        connection.execute(models.FileHash.__table__.insert(), [
            {"relative_path": path, "sha256": f"{index:064x}", "size_bytes": 1, "mtime_ns": 1}
            for index, path in enumerate(eligible)])
    before = hashes(library)
    assert len(before) == 5737

    def no_media_read(*_args, **_kwargs):
        raise AssertionError("a completed catalog must not open media")

    monkeypatch.setattr(hash_catalog, "_open_file", no_media_read)
    assert catalog_cli(["--once", "--lifecycle-exit"]) == 3
    assert hashes(library) == before
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM file_hashes").fetchone() == (5737,)
