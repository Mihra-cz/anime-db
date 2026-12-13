from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.metadata.service import confirm_anilist_candidate, refresh_title_metadata, unlink_title_metadata
from app.models import CatalogTitle, Video, utc_now
from test_completeness import NOW, add_video, make_title, page
from test_completeness_d2 import docket, get_editor, install, save_episode
from test_metadata_service import Provider, data


def install_h2(sessions):
    from app.tools import completeness_schema

    return completeness_schema.migrate_authority_schema(sessions.kw["bind"])


def displayed(client, title_id):
    response = client.get("/completeness", params={"page": 1})
    assert response.status_code == 200
    return next(row for row in response.context["rows"] if row.title_id == title_id)


def submit(client, row, action, **data):
    return client.post(
        f"/completeness/titles/{row.title_id}/authority",
        data={"action": action, "authority": row.authority_token, **data},
        follow_redirects=False,
    )


def hero_fixture(sessions, numbers=range(1, 13)):
    with sessions.begin() as session:
        parent = make_title(session, name="HERO", season=4, expected=13, external_id="97767")
        special = make_title(
            session, name="Episode 0", collection=parent.collection, season=4,
            kind="special", confirmed=False,
        )
        special.relative_root_path += "/Special"
        session.add_all(add_video(parent, f"S04E{n:02d}.mkv", n) for n in numbers)
        video = add_video(special, "High School DxD Hero - 00.mkv", None)
        video.file_type = "other"
        session.add(video)
        session.flush()
        return parent.id, special.id, video.id


def test_authority_controls_require_offline_schema(docket):
    _, client, sessions = docket
    parent_id, _, _ = hero_fixture(sessions)
    row = displayed(client, parent_id)
    assert (row.status, row.expected, row.available, row.missing) == (
        "incomplete", 13, 12, ("E13",),
    )
    response = client.post(f"/completeness/titles/{parent_id}/authority", data={
        "action": "manual", "authority": "unavailable", "reason": "Ověřený rozsah",
    })
    assert response.status_code == 503


def test_hero_coverage_clears_only_the_false_gap_and_can_be_revoked(docket):
    _, client, sessions = docket
    install(sessions)
    assert install_h2(sessions) is True
    assert install_h2(sessions) is False
    parent_id, special_id, video_id = hero_fixture(sessions)
    before = displayed(client, parent_id)
    assert before.missing == ("E13",)
    choice, = before.coverage_choices
    assert submit(client, before, "cover", supplementary=choice.authority).status_code == 303
    after = displayed(client, parent_id)
    assert (after.expected, after.standard_expected, after.available, after.metadata_covered) == (13, 12, 12, 13)
    assert (after.status, after.automatic_status, after.missing) == ("complete", "complete", ())
    html = client.get("/completeness?page=1").text
    assert "High School DxD Hero - 00.mkv" in html
    assert "Pokrytí metadat 13/13" in html
    with sessions() as session:
        parent = session.get(CatalogTitle, parent_id)
        special = session.get(CatalogTitle, special_id)
        video = session.get(Video, video_id)
        assert parent.metadata_record.episode_count == 13
        assert parent.effective_season_number == 4
        assert special.effective_part_type == "special"
        assert special.metadata_requirement_manual is None and special.metadata_record is None
        assert video.catalog_title_id == special_id and video.season_episode_number is None
    cover, = after.coverage
    assert submit(client, after, "revoke", decision_id=cover.id).status_code == 303
    restored = displayed(client, parent_id)
    assert (restored.status, restored.missing) == ("incomplete", ("E13",))
    with sessions() as session:
        assert session.connection().exec_driver_sql(
            "SELECT id, active FROM completeness_authorities"
        ).all() == [(cover.id, 0)]


def test_coverage_keeps_interior_gap_and_preserves_episode_work(docket):
    _, client, sessions = docket
    install(sessions)
    install_h2(sessions)
    parent_id, _, _ = hero_fixture(sessions, (n for n in range(1, 13) if n != 7))
    before = get_editor(client, parent_id)["row"]
    assert save_episode(client, parent_id, before.authority, 7, "seeking").status_code == 303
    choice, = before.coverage_choices
    assert submit(client, before, "cover", supplementary=choice.authority).status_code == 303
    after = displayed(client, parent_id)
    assert after.missing == ("E07",)
    assert after.automatic_status == "incomplete"
    assert get_editor(client, parent_id)["decisions"] == {7: "seeking"}


def test_manual_complete_leaves_factual_gaps_and_other_seasons_visible(docket):
    _, client, sessions = docket
    install(sessions)
    install_h2(sessions)
    parent_id, _, _ = hero_fixture(sessions)
    with sessions.begin() as session:
        collection = session.get(CatalogTitle, parent_id).collection
        other = make_title(session, name="Other Season", collection=collection, season=3, expected=2)
        session.add(add_video(other, "S03E01.mkv", 1))
        session.flush()
        other_id = other.id
    before = displayed(client, parent_id)
    assert submit(client, before, "manual", reason=" ").status_code == 400
    assert submit(client, before, "manual", reason="  Doložený rozsah  ").status_code == 303
    row = displayed(client, parent_id)
    assert (row.status, row.automatic_status, row.missing, row.available) == (
        "complete", "incomplete", ("E13",), 12,
    )
    assert row.manual_reason == "Doložený rozsah"
    assert "Kompletní (ručně)" in client.get("/completeness?page=1").text
    assert displayed(client, other_id).status == "incomplete"
    choice, = row.coverage_choices
    assert submit(client, row, "cover", supplementary=choice.authority).status_code == 303
    row = displayed(client, parent_id)
    assert row.automatic_status == "complete" and row.manual_reason == "Doložený rozsah"
    assert submit(client, row, "automatic").status_code == 303
    row = displayed(client, parent_id)
    assert row.status == "complete" and row.manual_reason is None and len(row.coverage) == 1
    assert submit(client, row, "revoke", decision_id=row.coverage[0].id).status_code == 303
    assert displayed(client, parent_id).status == "incomplete"


@pytest.mark.parametrize("change", ["link", "count", "season", "video"])
def test_meaningful_changes_require_new_confirmation(docket, change):
    _, client, sessions = docket
    install_h2(sessions)
    parent_id, _, video_id = hero_fixture(sessions)
    before = displayed(client, parent_id)
    choice, = before.coverage_choices
    assert submit(client, before, "cover", supplementary=choice.authority).status_code == 303
    assert submit(client, before, "manual", reason="Ověřeno").status_code == 303
    with sessions.begin() as session:
        title = session.get(CatalogTitle, parent_id)
        title.metadata_record.metadata_updated_at = utc_now()
        title.metadata_record.description = "Upravený popis"
    refreshed = displayed(client, parent_id)
    assert refreshed.authority_token == before.authority_token
    assert refreshed.manual_reason and len(refreshed.coverage) == 1
    with sessions.begin() as session:
        title = session.get(CatalogTitle, parent_id)
        if change == "link":
            title.external_links[0].external_id = "different"
            title.metadata_record.metadata_external_id = "different"
        elif change == "count":
            title.metadata_record.episode_count = 14
        elif change == "season":
            title.season_number = 5
        else:
            session.get(Video, video_id).mtime_ns += 1
    stale = displayed(client, parent_id)
    assert stale.coverage == () and stale.stale_authorities
    assert (stale.manual_reason is not None) == (change == "video")
    assert submit(client, before, "cover", supplementary=choice.authority).status_code == 409
    if change != "video":
        assert submit(client, before, "manual", reason="Stará stránka").status_code == 409
    assert "Znovu ověřit" in client.get("/completeness?page=1").text
    if change in {"link", "count"}:
        current_choice, = stale.coverage_choices
        assert submit(client, stale, "cover", supplementary=current_choice.authority).status_code == 303
        assert len(displayed(client, parent_id).coverage) == 1


def test_reconfirming_same_active_link_keeps_existing_decisions(docket):
    _, client, sessions = docket
    install(sessions)
    install_h2(sessions)
    parent_id, _, _ = hero_fixture(sessions, numbers=(1, 3))
    before = displayed(client, parent_id)
    choice, = before.coverage_choices
    assert submit(client, before, "cover", supplementary=choice.authority).status_code == 303
    assert submit(client, before, "manual", reason="Ověřeno").status_code == 303
    assert save_episode(client, parent_id, before.authority, 2, "seeking").status_code == 303
    decision_url = f"/completeness/collections/{before.collection_id}/decision"
    assert client.post(decision_url, data={
        "state": "not_interested", "authority": before.collection_authority,
    }, follow_redirects=False).status_code == 303
    saved = displayed(client, parent_id)

    with sessions.begin() as session:
        title = session.get(CatalogTitle, parent_id)
        link = confirm_anilist_candidate(
            session, title, "97767", Provider({"97767": data("97767", episodes=13)}),
            now=NOW + timedelta(days=1),
        )
        assert link.external_id == "97767"
    row = displayed(client, parent_id)
    assert row.authority_token == saved.authority_token
    assert row.manual_reason == "Ověřeno"
    assert tuple(item.id for item in row.coverage) == tuple(item.id for item in saved.coverage)
    assert get_editor(client, parent_id)["decisions"] == {2: "seeking"}
    assert page(client).context["collection_decisions"] == {before.collection_id: "not_interested"}


@pytest.mark.parametrize("transition", ["switch", "unlink", "reconfirm_format", "reconfirm_count"])
def test_changed_link_or_reconfirmed_range_cannot_inherit_old_authority(docket, transition):
    _, client, sessions = docket
    install(sessions)
    install_h2(sessions)
    with sessions.begin() as session:
        title = make_title(session, season=1, expected=13, external_id="97767")
        session.add_all(add_video(title, f"S01E{number:02d}.mkv", number) for number in (1, 2))
        title.metadata_record.metadata_updated_at = NOW
        session.flush()
        parent_id = title.id
    before = displayed(client, parent_id)
    assert save_episode(client, parent_id, before.authority, 3, "seeking").status_code == 303
    assert submit(client, before, "manual", reason="Stará autorita").status_code == 303
    assert client.post(f"/completeness/collections/{before.collection_id}/decision", data={
        "state": "not_interested", "authority": before.collection_authority,
    }, follow_redirects=False).status_code == 303
    provider = Provider({
        "97767": data("97767", episodes=13), "202": data("202", episodes=13),
    })
    with sessions.begin() as session:
        title = session.get(CatalogTitle, parent_id)
        if transition == "switch":
            confirm_anilist_candidate(session, title, "202", provider, now=NOW)
        elif transition == "unlink":
            unlink_title_metadata(session, title)
        elif transition == "reconfirm_format":
            provider.titles["97767"] = replace(provider.titles["97767"], format="ONA")
        else:
            provider.titles["97767"] = replace(provider.titles["97767"], episode_count=14)
    with sessions.begin() as session:
        title = session.get(CatalogTitle, parent_id)
        confirm_anilist_candidate(session, title, "97767", provider, now=NOW)
    row = displayed(client, parent_id)
    assert row.manual_reason is None and row.status == "incomplete", row.review
    assert get_editor(client, parent_id)["decisions"] == {}
    assert page(client).context["collection_decisions"] == {}
    assert submit(client, before, "manual", reason="Stará stránka").status_code == 409


def test_returning_provider_count_requires_new_h2_confirmation(docket):
    _, client, sessions = docket
    install(sessions)
    install_h2(sessions)
    with sessions.begin() as session:
        title = make_title(session, season=1, expected=4, external_id="97767")
        title.metadata_record.metadata_updated_at = NOW
        special = make_title(session, name="Explicit Special", collection=title.collection,
                             season=1, kind="special", confirmed=False)
        special.relative_root_path += "/Special"
        bonus = add_video(special, "Special.mkv")
        bonus.file_type = "special"
        other = make_title(session, name="Independent Season", collection=title.collection, season=3,
                           expected=2, external_id="303")
        session.add_all([
            add_video(title, "S01E01.mkv", 1), add_video(title, "S01E02.mkv", 2),
            bonus, add_video(other, "S03E01.mkv", 1),
        ])
        session.flush()
        parent_id, other_id = title.id, other.id
    before = displayed(client, parent_id)
    choice, = before.coverage_choices
    assert submit(client, before, "cover", supplementary=choice.authority).status_code == 303
    assert submit(client, before, "manual", reason="Původní potvrzení").status_code == 303
    assert submit(client, displayed(client, other_id), "manual", reason="Jiná sezóna").status_code == 303
    assert save_episode(client, parent_id, before.authority, 3, "seeking").status_code == 303
    cover_id = displayed(client, parent_id).coverage[0].id

    for expected in (5, 4):
        provider = Provider({"97767": data("97767", episodes=expected)})
        with sessions.begin() as session:
            title = session.get(CatalogTitle, parent_id)
            refresh_title_metadata(session, title, provider, now=NOW)
        row = displayed(client, parent_id)
        assert row.expected == expected, row.review
        assert row.coverage == () and row.manual_reason is None
        assert get_editor(client, parent_id)["decisions"] == {}
        assert displayed(client, other_id).manual_reason == "Jiná sezóna"

    refreshed_choice, = row.coverage_choices
    assert submit(client, row, "cover", supplementary=refreshed_choice.authority).status_code == 303
    assert submit(client, row, "manual", reason="Nové potvrzení").status_code == 303
    confirmed = displayed(client, parent_id)
    assert (confirmed.standard_expected, confirmed.missing, confirmed.manual_reason) == (3, ("E03",), "Nové potvrzení")
    assert confirmed.coverage[0].id != cover_id
    with sessions() as session:
        assert session.connection().exec_driver_sql(
            "SELECT count(*) FROM completeness_authorities WHERE title_id = ? AND active = 0",
            (parent_id,),
        ).scalar_one() == 2
        assert session.connection().exec_driver_sql(
            "SELECT state FROM completeness_decisions WHERE title_id = ?",
            (parent_id,),
        ).scalar_one() == "seeking"


def test_same_supplement_cannot_fill_two_scopes_or_override_numbering(docket):
    _, client, sessions = docket
    install_h2(sessions)
    first_id, child_id, _ = hero_fixture(sessions)
    with sessions.begin() as session:
        child = session.get(CatalogTitle, child_id)
        child.season_number = None
        second = make_title(session, name="Season 3", collection=child.collection, season=3, expected=2)
        video = add_video(second, "S03E01.mkv", 1)
        session.add(video)
        session.flush()
        second_id, video_id = second.id, video.id
    first = displayed(client, first_id)
    second = displayed(client, second_id)
    subject, = first.coverage_choices
    assert submit(client, first, "cover", supplementary=subject.authority).status_code == 303
    assert submit(client, first, "cover", supplementary=subject.authority).status_code == 303
    assert len(displayed(client, first_id).coverage) == 1
    assert submit(client, second, "cover", supplementary=subject.authority).status_code == 409
    first = displayed(client, first_id)
    assert submit(client, first, "revoke", decision_id=first.coverage[0].id).status_code == 303
    with sessions.begin() as session:
        video = session.get(Video, video_id)
        video.filename = "S03E02.mkv"
        video.season_episode_number = 2
    second = displayed(client, second_id)
    assert second.missing == ("E01",)
    assert submit(client, second, "cover", supplementary=subject.authority).status_code == 409


def test_offline_h2_cli_preserves_d2_and_accepts_v9_in_existing_gates(docket, tmp_path):
    import sqlite3
    from contextlib import closing

    from app.completeness_decisions import DECISIONS
    from app.target_execution_database import _known_tables, _schema
    from app.tools.completeness_schema import main
    from app.tools.hash_catalog import _validate_catalog_schema
    from test_nexus_first_run import load_first_run

    _, _, sessions = docket
    install(sessions)
    engine = sessions.kw["bind"]
    with engine.begin() as connection:
        connection.execute(DECISIONS.insert().values(
            collection_id=1, title_id=0, episode_number=0, authority='{"version":1}',
            state="not_interested",
        ))
    path = Path(engine.url.database)
    state = tmp_path / "offline-state"
    state.mkdir()
    (state / "runtime.lock").touch()
    inode = path.stat().st_ino
    args = ["--database", str(path), "--state-dir", str(state), "--migrate-authorities"]
    assert main(args) == 0
    assert main(args) == 0
    assert path.stat().st_ino == inode
    load_first_run()._validate_database(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        assert _known_tables(connection, _schema(connection))
    with engine.connect() as connection:
        _validate_catalog_schema(connection)
        assert connection.exec_driver_sql("PRAGMA user_version").scalar() == 9
        assert connection.scalar(select(DECISIONS.c.state)) == "not_interested"


def test_supplementary_media_parts_count_only_as_one_complete_item(docket):
    _, client, sessions = docket
    install_h2(sessions)
    parent_id, child_id, video_id = hero_fixture(sessions)
    with sessions.begin() as session:
        video = session.get(Video, video_id)
        video.media_part_number = 1
    assert displayed(client, parent_id).coverage_choices == ()
    with sessions.begin() as session:
        special = session.get(CatalogTitle, child_id)
        segment = add_video(special, "Special segment 2.mkv", None, media_part_number=2)
        segment.file_type = "other"
        session.add(segment)
    row = displayed(client, parent_id)
    choice, = row.coverage_choices
    assert submit(client, row, "cover", supplementary=choice.authority).status_code == 303
    row = displayed(client, parent_id)
    assert (row.standard_expected, row.available, len(row.coverage), row.metadata_covered) == (12, 12, 1, 13)


def test_same_supplement_can_be_confirmed_again_after_previous_scope_disappears(docket):
    _, client, sessions = docket
    install_h2(sessions)
    first_id, child_id, _ = hero_fixture(sessions)
    with sessions.begin() as session:
        child = session.get(CatalogTitle, child_id)
        child.season_number = None
        second = make_title(session, name="Second", collection=child.collection, season=3, expected=2)
        session.add(add_video(second, "S03E01.mkv", 1))
        session.flush()
        second_id = second.id
    row = displayed(client, first_id)
    choice, = row.coverage_choices
    assert submit(client, row, "cover", supplementary=choice.authority).status_code == 303
    with sessions.begin() as session:
        old_parent = session.get(CatalogTitle, first_id)
        old_parent.part_type = "other"
        for video in old_parent.videos:
            video.content_type_manual = "other"
    row = displayed(client, second_id)
    assert row.coverage == ()
    assert submit(client, row, "cover", supplementary=choice.authority).status_code == 303
    assert len(displayed(client, second_id).coverage) == 1


def test_supplements_with_colliding_logical_identities_are_not_offered(docket):
    _, client, sessions = docket
    install_h2(sessions)
    with sessions.begin() as session:
        parent = make_title(session, name="Same context", season=2, expected=3)
        session.add(add_video(parent, "S02E01.mkv", 1))
        for label in ("First folder", "Second folder"):
            special = make_title(
                session, name=label, collection=parent.collection, season=2,
                kind="special", confirmed=False,
            )
            special.relative_root_path += "/" + label
            video = add_video(special, "Special 01.mkv", None)
            video.file_type = "special"
            session.add(video)
        session.flush()
        parent_id = parent.id
    row = displayed(client, parent_id)
    assert row.coverage_choices == ()
    assert row.missing == ("E02–E03",)


def test_expected_cell_keeps_unknown_when_provider_count_is_not_authoritative(docket):
    import re

    _, client, sessions = docket
    install_h2(sessions)
    parent_id, _, _ = hero_fixture(sessions)
    with sessions.begin() as session:
        first = make_title(session, name="Split", season=1, part=1, expected=24, external_id="shared")
        second = make_title(
            session, name="Split", collection=first.collection, season=1, part=2,
            expected=24, external_id="shared",
        )
        session.add_all((add_video(first, "S01E01.mkv", 1), add_video(second, "S01E13.mkv", 13)))
    row = displayed(client, parent_id)
    choice, = row.coverage_choices
    assert submit(client, row, "cover", supplementary=choice.authority).status_code == 303
    html = client.get("/completeness?page=1").text
    cells = [
        re.sub(r"\s+", " ", cell).strip()
        for cell in re.findall(r'data-label="Očekáváno">(.*?)</td>', html, re.S)
    ]
    assert cells.count("Neznámé") == 2
    assert any(cell.startswith("13 ") and "Pokrytí metadat 13/13" in cell for cell in cells)
