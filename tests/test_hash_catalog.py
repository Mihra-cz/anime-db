import os
import sqlite3

import pytest
from sqlalchemy import select

from app.database import Base, make_engine, make_session_factory
from app import models
from app.scanner.service import iter_external_subtitles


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
