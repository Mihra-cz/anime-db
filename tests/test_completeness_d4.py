import re

from sqlalchemy import event

from app.database import make_engine, make_session_factory
from app.models import CatalogTitle, ExternalSubtitle, FileHash, UnresolvedExternalSubtitle, Video
from test_completeness import add_video, make_title, page, web


def test_overview_finds_all_seven_missing_parts_before_paging(web, monkeypatch):
    from app.tools.completeness_schema import migrate_authority_schema

    client, sessions = web
    with sessions.begin() as session:
        session.connection().exec_driver_sql("PRAGMA user_version=9")
        for i, expected in ((23, 3), (54, 2)):
            title = make_title(session, name=f"Series {i:03d}", expected=expected)
            session.add(add_video(title, "01.mkv", 1))
    migrate_authority_schema(sessions.kw["bind"])

    homepage = client.get("/")
    assert "<strong>2</strong> nekompletních částí" in homepage.text
    assert "Chybí <strong>3</strong> epizod" in homepage.text
    overview = page(client)
    assert "(2) · Chybí 3 epizody" in overview.text
    first_gap, second_gap = overview.context["result"].missing.rows
    assert (first_gap.missing_count, second_gap.missing_count) == (2, 1)

    authority_url = f"/completeness/titles/{first_gap.title_id}/authority"
    saved = client.post(
        authority_url,
        data={"action": "manual", "authority": first_gap.authority_token, "reason": "Ověřeno"},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    homepage = client.get("/")
    assert "<strong>1</strong> nekompletních částí" in homepage.text
    assert "Chybí <strong>1</strong> epizod" in homepage.text
    assert "(1) · Chybí 1 epizoda" in page(client).text

    filtered = page(client, q="Series 023")
    assert "(0) · Chybí 0 epizod" in filtered.text
    assert ">Kompletní (ručně)</span>" in filtered.text
    assert ">E02–E03</strong>" in filtered.text
    manual, = filtered.context["result"].other.rows
    assert (manual.status, manual.automatic_status, manual.missing) == (
        "complete", "incomplete", ("E02–E03",),
    )

    restored = client.post(
        authority_url,
        data={"action": "automatic", "authority": manual.authority_token},
        follow_redirects=False,
    )
    assert restored.status_code == 303
    homepage = client.get("/")
    assert "<strong>2</strong> nekompletních částí" in homepage.text
    assert "Chybí <strong>3</strong> epizod" in homepage.text
    assert "(2) · Chybí 3 epizody" in page(client).text

    with sessions.begin() as session:
        for i in range(211):
            if i in (23, 54):
                continue
            gap = i % 31 == 23
            title = make_title(
                session, name=f"Series {i:03d}", expected=3 if gap else 2, confirmed=i != 210,
            )
            session.add(add_video(title, "01.mkv", 1))
            if not gap:
                session.add(add_video(title, "02.mkv", 2))

    first = page(client)
    result = first.context["result"]
    assert re.search(r'<details[^>]+open[^>]*>\s*<summary>\s*Nekompletní sezóny a části', first.text)
    assert "(7) · Chybí 13 epizod" in first.text
    assert 'id="other-parts" open' not in first.text
    assert len(result.missing.rows) == 7
    assert result.missing.total_pages == 1
    assert all(row.status == "incomplete" for row in result.missing.rows)
    missing_ids = {row.title_id for row in result.missing.rows}
    other_ids = set()
    for number in range(1, 6):
        result = page(client, page=number).context["result"]
        assert missing_ids == {row.title_id for row in result.missing.rows}
        assert len(result.other.rows) == (50 if number < 5 else 4)
        assert not other_ids.intersection(row.title_id for row in result.other.rows)
        other_ids.update(row.title_id for row in result.other.rows)
    assert not missing_ids.intersection(other_ids)
    assert result.other.rows[-1].status == "review"
    filtered = page(client, q="SERIES 02").context["result"]
    assert len(filtered.missing.rows) == 1
    assert len(filtered.other.rows) == 9
    assert "Žádné prokazatelně chybějící epizody." in page(client, q="Series 000").text
    homepage = client.get("/")
    assert "Chybí <strong>13</strong> epizod" in homepage.text
    assert "<strong>7</strong> nekompletních částí" in homepage.text
    assert "<strong>1</strong> částí k ověření" in homepage.text

    with monkeypatch.context() as pagination:
        pagination.setattr("app.completeness.PAGE_SIZE", 5)
        second = page(client, missing_page=2)
        missing = second.context["result"].missing
        assert missing.page == 2 and len(missing.rows) == 2
        assert "(7) · Chybí 13 epizod" in second.text


def test_cache_refreshes_after_catalog_changes_in_same_and_other_connection(web, monkeypatch):
    from app import completeness

    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=3)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id = title.id
    calls = []
    original = completeness._build_inventory

    def counted(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(completeness, "_build_inventory", counted)
    assert page(client).context["result"].missing.rows[0].missing == ("E02–E03",)
    assert page(client).context["result"].missing.rows[0].missing_count == 2
    assert len(calls) == 1

    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        session.add(add_video(title, "02.mkv", 2))
    assert page(client).context["result"].missing.rows[0].missing == ("E03",)

    engine = make_engine(str(sessions.kw["bind"].url))
    try:
        with make_session_factory(engine).begin() as session:
            title = session.get(CatalogTitle, title_id)
            session.add(add_video(title, "03.mkv", 3))
    finally:
        engine.dispose()
    result = page(client).context["result"]
    assert not result.missing.rows and result.other.rows[0].status == "complete"


def test_home_status_counts_only_distinct_eligible_paths_and_get_does_not_scan(web, monkeypatch):
    client, sessions = web

    def unexpected(*args, **kwargs):
        raise AssertionError("GET accessed media or the hash worker")

    monkeypatch.setattr("app.tools.hash_catalog._open_file", unexpected)
    monkeypatch.setattr("app.tools.hash_catalog.run_batch", unexpected)
    monkeypatch.setattr("app.main.scan_library", unexpected)

    def store_hash(path):
        return FileHash(relative_path=path, sha256="a" * 64, size_bytes=1, mtime_ns=1, ctime_ns=1)

    with sessions.begin() as session:
        title = make_title(session, expected=2)
        available = add_video(title, "01.mkv", 1)
        session.add_all([
            available,
            Video(relative_path="Series/02.mkv", filename="02.mkv", root_folder="Series", size=1, mtime_ns=1),
            Video(relative_path="ImPoRt/03.mkv", filename="03.mkv", root_folder="ImPoRt", size=1, mtime_ns=1),
            ExternalSubtitle(relative_path="Series/01.srt", codec="srt"),
            UnresolvedExternalSubtitle(relative_path="Series/01.srt", filename="01.srt", extension=".srt"),
            UnresolvedExternalSubtitle(relative_path="IMPORT/01.srt", filename="01.srt", extension=".srt"),
            ExternalSubtitle(relative_path=available.relative_path, codec="srt"),
            store_hash(available.relative_path), store_hash("Series/01.srt"),
            store_hash("missing/old.mkv"), store_hash("ImPoRt/03.mkv"),
        ])
    seen = []

    def sql(_conn, _cursor, statement, _params, _context, _executemany):
        seen.append(statement.lstrip().split()[0].upper())

    engine = sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", sql)
    try:
        response = client.get("/")
        assert response.status_code == 200
        assert set(seen) == {"SELECT"}
        status = response.context["hash_progress"]
        assert (status.videos_done, status.videos_total, status.video_percent) == (1, 2, 50)
        assert (status.subtitles_done, status.subtitles_total) == (1, 1)
        assert status.label == "Rozpracováno"
        assert response.text.index("Stav AnimeDB") > response.text.index("Technický pohled")
        assert '<progress' in response.text
    finally:
        event.remove(engine, "before_cursor_execute", sql)

    with sessions.begin() as session:
        session.add(store_hash("Series/02.mkv"))
    assert client.get("/").context["hash_progress"].label == "Hotovo"
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE file_hashes")
    response = client.get("/")
    assert response.status_code == 200
    assert response.context["hash_progress"] is None
    assert "Nedostupné" in response.text


def test_build_revision_comes_from_image_file_and_nginx_headers_are_ignored(web, tmp_path):
    from app.build_info import read_build_revision

    client, _ = web
    metadata = tmp_path / "image-build-sha"
    sha = "1234567890abcdef1234567890abcdef12345678"
    metadata.write_text(sha + "\n")
    assert read_build_revision(metadata) == sha
    client.app.state.build_revision = read_build_revision(metadata)
    response = client.get("/completeness", headers={"X-AnimeDB-Nginx-Version": "9.9.9"})
    assert "AnimeDB V6.5" in response.text and sha in response.text
    assert 'id="animedb-nginx-version">Neznámé<' in response.text
    assert "9.9.9" not in response.text
    metadata.write_text("invalid")
    assert read_build_revision(metadata) is None
    assert read_build_revision(tmp_path / "absent") is None


def test_independent_pagers_preserve_search_and_return_after_decisions(web):
    from app.tools.completeness_schema import migrate_decisions_schema

    client, sessions = web
    with sessions.begin() as session:
        session.connection().exec_driver_sql("PRAGMA user_version=9")
        for i in range(102):
            missing = i % 2 == 0
            title = make_title(session, name=f"Series {i:03d}", expected=2)
            session.add(add_video(title, "01.mkv", 1))
            if not missing:
                session.add(add_video(title, "02.mkv", 2))
    migrate_decisions_schema(sessions.kw["bind"])

    default = page(client, q="Series")
    assert "/completeness?q=Series&amp;missing_page=2#missing-episodes" in default.text
    assert 'id="other-parts" open' not in page(client, q="Series", missing_page=2).text

    overview = page(client, q="Series", page=2, missing_page=2)
    result = overview.context["result"]
    missing, = result.missing.rows
    other, = result.other.rows
    assert (result.missing.total_pages, result.other.total_pages) == (2, 2)
    assert missing.title_id != other.title_id and missing.collection_id != other.collection_id
    assert 'id="other-parts" open' in overview.text
    assert 'q=Series&amp;page=2&amp;missing_page=2' in overview.text

    path = f"/completeness/titles/{missing.title_id}/episodes"
    params = {"q": "Series", "page": 2, "missing_page": 2}
    response = client.get(path, params=params)
    assert response.status_code == 200 and response.context["row"].title_id == missing.title_id
    back_url = response.context["back_url"]
    assert back_url == "/completeness?q=Series&page=2&missing_page=2"
    assert 'name="missing_page" value="2"' in response.text
    saved = client.post(path, data={
        **params, "number": 2, "state": "awaiting_import", "authority": missing.authority,
    }, follow_redirects=False)
    assert saved.status_code == 303
    reopened = client.get(saved.headers["location"])
    assert reopened.context["decisions"] == {2: "awaiting_import"}
    assert reopened.context["back_url"] == back_url
    assert reopened.context["row"].status == "incomplete"

    saved = client.post(f"/completeness/collections/{other.collection_id}/decision", data={
        **params, "state": "not_interested", "authority": other.collection_authority,
    }, follow_redirects=False)
    assert saved.status_code == 303 and saved.headers["location"] == back_url
    assert client.get(back_url).context["collection_decisions"] == {other.collection_id: "not_interested"}


def test_cross_collection_assignment_cannot_offer_a_false_gap(web):
    client, sessions = web
    with sessions.begin() as session:
        first = make_title(session, name="First", expected=2)
        second = make_title(session, name="Second", kind="title", season=None, confirmed=False)
        foreign = add_video(second, "02.mkv", 2)
        foreign.catalog_collection = first.collection
        session.add_all([add_video(first, "01.mkv", 1), foreign])
        session.flush()
        title_id = first.id
    overview = page(client).context["result"]
    first = next(row for row in overview.rows if row.title_id == title_id)
    editor = client.get(f"/completeness/titles/{title_id}/episodes").context["row"]
    assert first.status == editor.status == "review"
    assert first.missing is None and editor.missing is None
