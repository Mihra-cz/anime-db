import codecs
import csv
from datetime import date
from io import StringIO
import re

from sqlalchemy import event

from app.completeness import load_completeness_title
from app.completeness_decisions import (
    AUTHORITIES, DECISIONS, collection_authority, save_authority, save_decision,
)
from app.hierarchy_authority import activate_manual_hierarchy_snapshot
from app.models import (
    CatalogTitle, ExternalSubtitle, ExternalSubtitleCompatibility, InternalSubtitle,
    UnresolvedExternalSubtitle, VideoVariantGroup,
)
from app.numbering import recalculate_title_numbering, set_title_numbering
from test_completeness import NOW, add_video, make_title
from test_completeness_d2 import docket


EXPORT = "/catalog/export.csv"


def download(client):
    response = client.get(EXPORT)
    assert response.status_code == 200
    return list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"), newline=""), delimiter=";"))


def install_extensions(sessions):
    with sessions.begin() as session:
        DECISIONS.create(session.connection())
        AUTHORITIES.create(session.connection())


def test_download_is_a_read_only_attachment_with_current_title_preference(docket, monkeypatch):
    settings, client, sessions = docket
    with sessions.begin() as session:
        title = make_title(session)
        title.metadata_record.title_romaji = 'Příběh; "夜"\nDalší'
        title.metadata_record.title_english = "English title"
        session.add(add_video(title, "S02E01.mkv", 1))
        formula = make_title(session, name=" =1+1", confirmed=False)
        session.add(add_video(formula, "S02E01.mkv", 1))

    assert f'href="{EXPORT}"' in client.get("/").text
    assert "Exportovat katalog do CSV" in client.get("/").text
    assert client.post(EXPORT).status_code == 405

    def unexpected_guard(*args, **kwargs):
        raise AssertionError("GET export entered the V6 write guard")

    monkeypatch.setattr("app.main.ordinary_scan_admission", unexpected_guard)
    db = settings.metadata_artwork_directory.parent / "decisions.db"
    before = db.read_bytes()
    statements = []

    def sql(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)
        assert statement.lstrip().upper().startswith("SELECT")

    event.listen(sessions.kw["bind"], "before_cursor_execute", sql)
    response = client.get(EXPORT, params={"q": "missing", "page": 99, "filter": "films"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    filename = re.fullmatch(r'attachment; filename="AnimeDB-(\d{4}-\d{2}-\d{2})\.csv"',
                            response.headers["content-disposition"])
    assert filename and date.fromisoformat(filename[1]) == date.today()
    assert response.content.startswith(codecs.BOM_UTF8)
    assert '"Příběh; ""夜""\nDalší";'.encode("utf-8") in response.content
    assert b"Anime/Synthetic" not in response.content
    rows = download(client)
    assert {row["Anime / kolekce"] for row in rows} == {"Příběh; \"夜\"\nDalší", "'=1+1"}
    assert next(row for row in rows if row["Anime / kolekce"] == "'=1+1")["Očekávaný počet (metadata)"] == ""
    client.post("/preferences/title-name", data={"preference": "english"}, follow_redirects=False)
    assert any(row["Název části"] == "English title" for row in download(client))
    assert statements
    assert db.read_bytes() == before


def test_catalog_parts_and_logical_counts_use_persisted_authority(docket):
    _, client, sessions = docket
    install_extensions(sessions)
    with sessions.begin() as session:
        hero = make_title(session, name="High School DxD HERO", season=4, expected=13)
        tv = VideoVariantGroup(catalog_title=hero, manual_label="TV")
        bd = VideoVariantGroup(catalog_title=hero, manual_label="BD")
        primary = add_video(hero, "TV/S04E01.mkv", 1, video_variant_group=tv, media_part_number=1)
        session.add_all([
            primary,
            add_video(hero, "TV/segment/S04E01.mkv", 1, video_variant_group=tv, media_part_number=2),
            add_video(hero, "BD/S04E01.mkv", 1, video_variant_group=bd),
            add_video(hero, "Copy/S04E01.mkv", 1, duplicate_of=primary),
            *(add_video(hero, f"S04E{n:02d}.mkv", n) for n in range(2, 13)),
            add_video(hero, "Opening.mkv", content_type_manual="op"),
        ])
        for name, kind, season, root in (
            ("Epizoda 0", "special", 4, "special"),
            ("Film", "film", None, "film"),
            ("Bonusy", "bonus", None, "bonus"),
            ("OVA", "ova", None, "ova"),
        ):
            child = make_title(
                session, name=name, collection=hero.collection, kind=kind, season=season,
                confirmed=kind == "ova", expected=7,
            )
            child.relative_root_path += "/" + root
            if kind == "ova":
                child.metadata_record.format = "OVA"
            video = add_video(child, "Disk.mkv")
            video.file_type = kind
            session.add(video)
        for part, kind in ((1, "part"), (2, "cour")):
            title = make_title(session, name="Arc", collection=hero.collection, season=9,
                               part=part, expected=2, external_id=kind)
            activate_manual_hierarchy_snapshot(
                title, part_type=kind, season_number=5, part_number=part,
                season_label=None, sort_order=None, verified_at=NOW,
            )
            set_title_numbering(title, "part_local", 0)
            video = add_video(title, "E01.mkv")
            session.add(video)
            recalculate_title_numbering(title, [video])
        session.flush()
        hero_id = hero.id
    with sessions.begin() as session:
        row = load_completeness_title(session, hero_id, "romaji")
        choice = next(choice for choice in row.coverage_choices if choice.label.startswith("Epizoda 0"))
        save_authority(session, owner=(row.collection_id, row.title_id),
                       parent_authority=row.authority_token, subject_key=choice.key,
                       subject_authority=choice.authority)

    rows = download(client)
    assert [row["Typ části"] for row in rows] == ["Sezóna", "Special", "Part", "Cour", "Film", "OVA", "Bonus"]
    hero, special, part, cour, film, ova, bonus = rows
    assert hero["Dostupné standardní epizody"] == "12"
    assert hero["Očekávaný počet (metadata)"] == "13"
    assert hero["Pokrytí rozsahu (H2)"] == "13 z 13"
    assert hero["Potvrzené doplňkové pokrytí (H2)"] == "1"
    assert hero["Chybějící standardní epizody"] == "0"
    assert hero["Stav úplnosti"] == "Kompletní"
    assert hero["Typy doplňků"] == "OP 1"
    assert (part["Sezóna"], part["Part / Cour"], part["Dostupné standardní epizody"]) == ("5", "1", "1")
    assert (cour["Sezóna"], cour["Part / Cour"], cour["Dostupné standardní epizody"]) == ("5", "2", "1")
    for row in (special, film, ova, bonus):
        assert row["Stav úplnosti"] == "Nehodnotí se"
        assert row["Chybějící standardní epizody"] == ""
    assert film["Dostupné filmy"] == "1"
    assert all(row["Dostupné doplňkové položky"] == "1" for row in (special, ova, bonus))


def test_external_language_coverage_preserves_pairs_candidates_and_workflow(docket):
    _, client, sessions = docket
    with sessions.begin() as session:
        title = make_title(session, expected=3)
        tv = VideoVariantGroup(catalog_title=title, manual_label="TV")
        bd = VideoVariantGroup(catalog_title=title, manual_label="BD")
        first = add_video(title, "TV/S02E01.mkv", 1, video_variant_group=tv,
                          manual_hardsub_cs=True, manual_hardsub_verified_at=NOW)
        alternate = add_video(title, "BD/S02E01.mkv", 1, video_variant_group=bd,
                              czsk_availability_manual="seeking")
        second = add_video(title, "S02E02.mkv", 2, video_variant_group=tv,
                           czsk_availability_manual="unavailable", manual_hardsub_verified_at=NOW)
        second_alternate = add_video(title, "BD/S02E02.mkv", 2, video_variant_group=bd)
        third = add_video(title, "S02E03.mkv", 3, media_part_number=1, manual_hardsub_sk=True)
        segment = add_video(title, "Segment/S02E03.mkv", 3, media_part_number=2)
        duplicate = add_video(title, "Copy/S02E01.mkv", 1, duplicate_of=first)
        second.internal_subtitles = [
            InternalSubtitle(stream_index=1, normalized_language="cs", manual_language="ja"),
            InternalSubtitle(stream_index=2, normalized_language="unknown"),
        ]
        for n, video, detected, manual, status in (
            (1, first, "en", "cs", "confirmed_compatible"),
            (2, second, "sk", None, "automatic_match"),
            (3, second, "cs", None, "confirmed_incompatible"),
            (4, third, "cs", None, "automatic_match"),
            (5, duplicate, "sk", None, "confirmed_compatible"),
        ):
            video.external_subtitle_compatibilities.append(ExternalSubtitleCompatibility(
                external_subtitle=ExternalSubtitle(
                    relative_path=f"NAS/Anime/{n}.ass", codec="ass",
                    normalized_language=detected, manual_language=manual,
                ),
                status=status, match_method="filename" if status == "automatic_match" else "manual",
                verified_at=None if status == "automatic_match" else NOW,
            ))
        session.add_all([first, alternate, second, second_alternate, third, segment, duplicate, UnresolvedExternalSubtitle(
            relative_path="NAS/Anime/not-matched.srt", filename="not-matched.srt", extension=".srt",
            normalized_language="cs", status="confirmed_no_match",
        )])
    row, unresolved = download(client)
    assert row["Externí CZ — pokrytí"] == "Mám 1 z 3 | Potvrzeno 1 | S automatikou 0"
    assert row["Externí SK — pokrytí"] == "Mám 1 z 3 | Potvrzeno 0 | S automatikou 1"
    # Compatibility also offers the second segment of E03 as an unverified target.
    assert row["Externí CZ — evidence"] == "Částečné 1 | Kandidát 3 | Nekompatibilní pár 1"
    assert row["Externí CZ/SK — ruční stav"] == "Sháním 1 | Neexistují 1"
    assert row["Interní titulky"] == "JA | Neznámý jazyk"
    assert row["CZ hardsub"] == "Ano | Ne | Neurčeno"
    assert row["SK hardsub"] == "Ne | Neurčeno"
    assert unresolved["Název části"] == "Nepřiřazené externí titulky"
    assert unresolved["Externí CZ — evidence"] == "Potvrzeno bez odpovídajícího videa 1"
    assert unresolved["Externí CZ — pokrytí"] == ""


def test_effective_and_historical_d2_h2_decisions_stay_distinct(docket):
    _, client, sessions = docket
    install_extensions(sessions)
    with sessions.begin() as session:
        title = make_title(session, expected=3)
        session.add(add_video(title, "S02E01.mkv", 1))
        session.flush()
        title_id = title.id
    with sessions.begin() as session:
        row = load_completeness_title(session, title_id, "romaji")
        for number, state in ((2, "seeking"), (3, "awaiting_import")):
            save_decision(session, collection_id=row.collection_id, title_id=title_id,
                          episode_number=number, authority=row.authority, state=state)
        save_decision(session, collection_id=row.collection_id, title_id=0, episode_number=0,
                      authority=collection_authority(session.get(CatalogTitle, title_id).collection),
                      state="not_interested")
        save_authority(session, owner=(row.collection_id, title_id),
                       parent_authority=row.authority_token, reason="Ověřený rozsah")
        session.execute(AUTHORITIES.insert().values(
            collection_id=row.collection_id, title_id=title_id, parent_authority=row.authority_token,
            reason="Odvolané rozhodnutí", active=False,
        ))
        session.add(add_video(session.get(CatalogTitle, title_id), "S02E03.mkv", 3))

    row, = download(client)
    assert row["Stav úplnosti"] == "Kompletní (ručně)"
    assert row["Ruční úplnost (H2)"] == "Potvrzeno"
    assert row["Chybějící standardní epizody"] == "1"
    assert row["Rozhodnutí kolekce"] == "Nebavilo / nebudu shánět"
    assert row["Práce s epizodami (D2)"] == "E02 Sháním"
    assert row["Historie D2"] == "E03 Mám / čeká na import"
    assert row["Historie H2"] == "Ruční úplnost neplatná 1"
    with sessions.begin() as session:
        session.get(CatalogTitle, title_id).metadata_record.episode_count = 4
    row, = download(client)
    assert row["Stav úplnosti"] == "Nekompletní"
    assert row["Práce s epizodami (D2)"] == ""
    assert row["Historie D2"] == "E02 Sháním | E03 Mám / čeká na import"
    assert row["Ruční úplnost (H2)"] == ""
    assert row["Historie H2"] == "Ruční úplnost neplatná 2"
    with sessions.begin() as session:
        session.get(CatalogTitle, title_id).collection.relative_root_path = "Synthetic/moved"
    row, = download(client)
    assert row["Rozhodnutí kolekce"] == ""
    assert row["Historie D2"] == "Nebavilo / nebudu shánět | E02 Sháním | E03 Mám / čeká na import"


def test_whole_catalog_does_not_query_per_title_or_video(docket):
    _, client, sessions = docket
    statements = []

    def sql(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    event.listen(sessions.kw["bind"], "before_cursor_execute", sql)

    def seed(start, stop):
        with sessions.begin() as session:
            for n in range(start, stop):
                title = make_title(session, name=f"Anime {n}", expected=1)
                episode = add_video(title, "S02E01.mkv", 1)
                episode.internal_subtitles = [InternalSubtitle(stream_index=1, normalized_language="ja")]
                episode.external_subtitle_compatibilities = [ExternalSubtitleCompatibility(
                    external_subtitle=ExternalSubtitle(
                        relative_path=f"Synthetic/{n}.srt", codec="srt", normalized_language="cs",
                    ),
                    status="automatic_match", match_method="filename",
                )]
                session.add(episode)

    seed(1, 2)
    statements.clear()
    assert len(download(client)) == 1
    small = len(statements)
    seed(2, 16)
    statements.clear()
    rows = download(client)
    assert [row["Anime / kolekce"] for row in rows] == [f"Anime {n} Romaji" for n in range(1, 16)]
    assert len(statements) == small
