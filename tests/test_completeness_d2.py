from dataclasses import replace
import html
import json
import re

import httpx
import pytest
from sqlalchemy import event
from starlette.testclient import TestClient

from app.config import Settings
from app.database import Base
from app.main import create_app
from app.metadata.service import refresh_title_metadata
from app.models import CatalogTitle
from app.numbering import set_title_numbering
from test_completeness import NOW, add_video, make_title, page
from test_metadata_service import Provider, data


@pytest.fixture
def docket(tmp_path):
    settings = Settings(
        anime_path=tmp_path / "synthetic-media",
        database_url=f"sqlite:///{tmp_path / 'decisions.db'}",
        metadata_artwork_directory=tmp_path / "artwork",
        metadata_download_artwork=False,
    )
    app = create_app(settings)
    sessions = app.state.sessions
    with sessions.begin() as session:
        Base.metadata.create_all(session.connection())
        session.connection().exec_driver_sql("PRAGMA user_version=9")
    return settings, TestClient(app), sessions


def test_automatic_states_use_saved_metadata_without_network(docket, monkeypatch):
    _, client, sessions = docket

    local_send = httpx.Client.send

    def unexpected_network(client, request, *args, **kwargs):
        # Starlette's TestClient also sends through httpx, to its local transport.
        if request.url.host != "testserver":
            pytest.fail("Completeness attempted online metadata lookup")
        return local_send(client, request, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "send", unexpected_network)
    with sessions.begin() as session:
        for name, present, confirmed, status in (
            ("Full", 2, True, "FINISHED"),
            ("Gap", 1, True, "FINISHED"),
            ("Review", 2, False, None),
            ("Releasing", 2, True, "RELEASING"),
        ):
            title = make_title(session, name=name, expected=2, confirmed=confirmed)
            if confirmed:
                title.metadata_record.status = status
            session.add_all(add_video(title, f"{i:02d}.mkv", i) for i in range(1, present + 1))
    response = client.get("/completeness")
    assert response.status_code == 200
    assert {row.name.split()[0]: row.status for row in response.context["rows"]} == {
        "Full": "complete", "Gap": "incomplete", "Review": "review", "Releasing": "review",
    }
    assert all(label in response.text for label in ("Kompletní", "Nekompletní", "K ověření"))


def install(sessions):
    from app.tools.completeness_schema import migrate_decisions_schema

    assert migrate_decisions_schema(sessions.kw["bind"]) is True


def get_editor(client, title_id, **params):
    response = client.get(f"/completeness/titles/{title_id}/episodes", params=params)
    assert response.status_code == 200
    return response.context


def save_episode(client, title_id, authority, number, state, **params):
    return client.post(
        f"/completeness/titles/{title_id}/episodes",
        data={"authority": authority, "number": number, "state": state, **params},
        follow_redirects=False,
    )


def test_decisions_survive_restart_and_do_not_change_fact(docket):
    settings, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        first = make_title(session, name="First", expected=4)
        second = make_title(session, name="Second", expected=4)
        session.add_all([add_video(first, "01.mkv", 1), add_video(second, "01.mkv", 1)])
        session.flush()
        first_id, second_id = first.id, second.id
    row = get_editor(client, first_id)["row"]
    for number, state in ((2, "awaiting_import"), (3, "seeking"), (4, "will_not_seek")):
        response = save_episode(client, first_id, row.authority, number, state, q="First", page=2)
        assert response.status_code == 303
        assert response.headers["location"].endswith("?q=First&page=2&episode_page=1")

    sessions.kw["bind"].dispose()
    restarted = create_app(settings)
    client = TestClient(restarted)
    context = get_editor(client, first_id)
    assert context["decisions"] == {2: "awaiting_import", 3: "seeking", 4: "will_not_seek"}
    assert context["row"].status == "incomplete"
    assert context["row"].missing == ("E02–E04",)
    assert get_editor(client, second_id)["decisions"] == {}
    assert save_episode(client, first_id, row.authority, 2, "seeking").status_code == 303
    assert save_episode(client, first_id, row.authority, 3, "undecided").status_code == 303
    assert get_editor(client, first_id)["decisions"] == {2: "seeking", 4: "will_not_seek"}

    with restarted.state.sessions.begin() as session:
        title = session.get(type(first), first_id)
        session.add_all(add_video(title, f"{i:02d}.mkv", i) for i in (2, 3, 4))
    context = get_editor(client, first_id)
    assert context["row"].status == "complete"
    assert context["decisions"] == {}
    assert save_episode(client, first_id, row.authority, 2, "seeking").status_code == 409


def test_collection_decision_is_independent_and_can_be_cleared(docket):
    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        collection_id = title.catalog_collection_id
    response = client.get("/completeness")
    match = re.search(r'name="authority" value="([^"]+)"', response.text)
    authority = html.unescape(match[1])
    path = f"/completeness/collections/{collection_id}/decision"
    for state in ("not_interested", "undecided"):
        result = client.post(path, data={
            "state": state, "authority": authority, "q": "Synthetic", "page": 2,
        }, follow_redirects=False)
        assert result.status_code == 303
        assert result.headers["location"] == "/completeness?q=Synthetic&page=2"
        response = client.get("/completeness")
        assert response.context["rows"][0].status == "incomplete"
        assert response.context["collection_decisions"].get(collection_id, "undecided") == state


def test_authority_changes_hide_but_preserve_old_decisions(docket):
    from app.models import CatalogTitle

    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id = title.id
    row = get_editor(client, title_id)["row"]
    assert save_episode(client, title_id, row.authority, 2, "seeking").status_code == 303

    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        title.external_links[0].external_id = "new-record"
    assert get_editor(client, title_id)["row"].status == "review"
    assert save_episode(client, title_id, row.authority, 2, "seeking").status_code == 409
    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        title.metadata_record.metadata_external_id = "new-record"
    context = get_editor(client, title_id)
    assert context["row"].status == "incomplete"
    assert context["decisions"] == {}
    assert save_episode(client, title_id, row.authority, 2, "undecided").status_code == 409
    assert save_episode(client, title_id, context["row"].authority, 2, "will_not_seek").status_code == 303
    with sessions() as session:
        assert session.connection().exec_driver_sql(
            "SELECT state FROM completeness_decisions ORDER BY state"
        ).scalars().all() == ["seeking", "will_not_seek"]


def test_large_gap_editors_paginate_and_get_remains_read_only(docket):
    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=1_000_000)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id = title.id
    statements = []

    def record(*args):
        statements.append(args[2].lstrip().split()[0].upper())

    engine = sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        context = get_editor(client, title_id, episode_page=20_000)
        client.get("/completeness")
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert context["numbers"][-1] == 1_000_000
    assert len(context["numbers"]) <= 50
    assert set(statements) == {"SELECT"}


def test_rejects_cross_site_and_stale_hierarchy_submission(docket):
    from app.models import CatalogTitle

    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id = title.id
    row = get_editor(client, title_id)["row"]
    path = f"/completeness/titles/{title_id}/episodes"
    data = {"number": 2, "authority": row.authority, "state": "seeking"}
    assert client.post(path, data=data, headers={"Origin": "https://foreign.invalid"}).status_code == 403
    assert client.post(path, data={"number": 2, "authority": row.authority}).status_code == 422
    assert client.post(path, data={**data, "state": "have"}).status_code == 400
    assert client.post(path, data={**data, "number": 1}).status_code == 409
    assert save_episode(client, title_id, row.authority, 2, "seeking").status_code == 303
    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        title.season_number = 3
    assert get_editor(client, title_id)["decisions"] == {}
    assert client.post(path, data=data).status_code == 409


def test_collection_decision_does_not_transfer_to_rebound_collection(docket):
    from app.models import CatalogTitle

    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.flush()
        title_id, collection_id = title.id, title.catalog_collection_id
    response = client.get("/completeness")
    authority = response.context["rows"][0].collection_authority
    path = f"/completeness/collections/{collection_id}/decision"
    saved = {"state": "not_interested", "authority": authority}
    assert client.post(path, data=saved, follow_redirects=False).status_code == 303
    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        title.external_links[0].external_id = "different-anime"
        title.metadata_record.metadata_external_id = "different-anime"
    assert client.get("/completeness").context["collection_decisions"] == {}
    assert client.post(path, data=saved).status_code == 409
    with sessions() as session:
        assert session.connection().exec_driver_sql(
            "SELECT state FROM completeness_decisions"
        ).scalar() == "not_interested"


def test_stored_metadata_revision_cannot_reuse_old_episode_decision(docket):
    from app.models import CatalogTitle, utc_now

    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id = title.id
    row = get_editor(client, title_id)["row"]
    assert save_episode(client, title_id, row.authority, 2, "seeking").status_code == 303
    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        title.metadata_record.format = "ONA"
        title.metadata_record.metadata_updated_at = utc_now()
    context = get_editor(client, title_id)
    assert context["row"].status == "incomplete"
    assert context["decisions"] == {}
    assert save_episode(client, title_id, row.authority, 2, "will_not_seek").status_code == 409


def test_cosmetic_refresh_preserves_episode_work_from_legacy_snapshot(docket):
    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=4, external_id="101")
        title.metadata_record.metadata_updated_at = NOW
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id = title.id
        collection_id = title.catalog_collection_id

    legacy = get_editor(client, title_id)["row"].authority
    assert json.loads(legacy)["metadata_updated_at"] == "2026-01-01T00:00:00"
    decisions = {2: "seeking", 3: "awaiting_import", 4: "will_not_seek"}
    with sessions.begin() as session:
        for number, state in decisions.items():
            session.connection().exec_driver_sql(
                "INSERT INTO completeness_decisions VALUES (?, ?, ?, ?, ?)",
                (collection_id, title_id, number, legacy, state),
            )
    assert get_editor(client, title_id)["decisions"] == decisions

    payload = replace(data("101", english="New title", description="New synopsis", episodes=4),
                      cover_image_url="https://img/new-cover.jpg")
    with sessions.begin() as session:
        title = session.get(CatalogTitle, title_id)
        refreshed = refresh_title_metadata(session, title, Provider({"101": payload}))
        assert (refreshed.display_title, refreshed.description, refreshed.cover_image_url) == (
            "New title", "New synopsis", "https://img/new-cover.jpg",
        )
    editor = get_editor(client, title_id)
    assert editor["row"].missing == ("E02–E04",)
    assert editor["decisions"] == decisions


@pytest.mark.parametrize("new_main_kind", ["season", "cour"])
def test_legacy_collection_work_ignores_supplements_but_checks_new_main_parts(docket, new_main_kind):
    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, name="Main", expected=2, season=1)
        session.add(add_video(title, "S01E01.mkv", 1))
        extra = make_title(session, name="Existing OVA", kind="ova", season=None,
                           collection=title.collection, confirmed=False)
        session.flush()
        collection_id = title.catalog_collection_id
        extra_id = extra.id
        session.refresh(extra, ["created_at"])
        extra_created = extra.created_at.isoformat()

    initial = page(client).context
    row, = initial["rows"]
    snapshot = json.loads(row.collection_authority)
    snapshot["members"] = [member for member in snapshot["members"] if member["title_id"] != extra_id]
    snapshot["members"].append(dict(
        title_id=extra_id, created_at=extra_created, part_type="ova", season=None,
        part=None, metadata=None,
    ))
    legacy = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    with sessions.begin() as session:
        session.connection().exec_driver_sql(
            "INSERT INTO completeness_decisions VALUES (?, 0, 0, ?, 'not_interested')",
            (collection_id, legacy),
        )
    assert page(client).context["collection_decisions"] == {collection_id: "not_interested"}

    with sessions.begin() as session:
        collection = session.get(CatalogTitle, row.title_id).collection
        for kind in ("ova", "bonus", "special"):
            extra = make_title(session, kind=kind, collection=collection, season=1, confirmed=False)
            extra.relative_root_path += f"/{kind}"
    overview = page(client).context
    assert overview["collection_decisions"] == {collection_id: "not_interested"}
    assert overview["result"].episodes_missing == 1

    decision_url = f"/completeness/collections/{collection_id}/decision"
    authority = overview["rows"][0].collection_authority
    cleared = client.post(decision_url, data={"authority": authority, "state": "undecided"},
                          follow_redirects=False)
    assert cleared.status_code == 303
    assert page(client).context["collection_decisions"] == {}
    with sessions.begin() as session:
        session.connection().exec_driver_sql(
            "INSERT INTO completeness_decisions VALUES (?, 0, 0, ?, 'not_interested')",
            (collection_id, legacy),
        )
        collection = session.get(CatalogTitle, row.title_id).collection
        new = make_title(session, name="New main part", kind=new_main_kind, collection=collection,
                         part=2 if new_main_kind == "cour" else None, season=2, expected=2)
        if new_main_kind == "cour":
            set_title_numbering(new, "part_local", 0)
        session.add(add_video(new, "S02E01.mkv", 1))
    assert page(client).context["collection_decisions"] == {}
    with sessions() as session:
        assert session.connection().exec_driver_sql(
            "SELECT authority FROM completeness_decisions"
        ).scalar_one() == legacy


HOSTILE_QUERIES = [
    "Šíleně žluťoučký kůň", "進撃の巨人", "https://evil.example/", "//evil.example",
    "\\\\evil.example", "/\\evil.example", "%2F%2Fevil.example%3Fnext%3D1", "a&page=9#frag",
]


def _local_redirect(response, path, **expected):
    from urllib.parse import parse_qs, urlsplit

    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert (location.scheme, location.netloc, location.path, location.fragment) == ("", "", path, "")
    assert parse_qs(location.query, keep_blank_values=True) == {
        key: [str(value)] for key, value in expected.items()
    }


@pytest.mark.parametrize("query", HOSTILE_QUERIES)
def test_post_redirects_stay_on_the_internal_completeness_routes(docket, query):
    from app.catalog import normalize_search_query

    _, client, sessions = docket
    install(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=3)
        session.add(add_video(title, "01.mkv", 1))
        session.flush()
        title_id, collection_id = title.id, title.catalog_collection_id
    row = get_editor(client, title_id)["row"]
    expected_q = normalize_search_query(query)
    _local_redirect(
        save_episode(client, title_id, row.authority, 2, "seeking", q=query, page=3, episode_page=2),
        f"/completeness/titles/{title_id}/episodes", q=expected_q, page=3, episode_page=2,
    )
    _local_redirect(
        client.post(f"/completeness/collections/{collection_id}/decision", data={
            "state": "not_interested", "authority": row.collection_authority, "q": query, "page": 4,
        }, follow_redirects=False),
        "/completeness", q=expected_q, page=4,
    )

    def stored():
        with sessions() as session:
            return session.connection().exec_driver_sql(
                "SELECT * FROM completeness_decisions ORDER BY 1, 2, 3, 4").all()

    before = stored()
    rejected = [
        save_episode(client, title_id, row.authority, 2, query, q=query),
        save_episode(client, title_id, "stale", 2, "seeking", q=query),
        client.post(f"/completeness/collections/{collection_id}/decision", data={
            "state": query, "authority": row.collection_authority, "q": query,
        }, follow_redirects=False),
        client.post(f"/completeness/collections/{collection_id}/decision", data={
            "state": "undecided", "authority": "stale", "q": query,
        }, follow_redirects=False),
    ]
    assert [response.status_code for response in rejected] == [400, 409, 400, 409]
    assert not any("location" in response.headers for response in rejected)
    assert stored() == before
