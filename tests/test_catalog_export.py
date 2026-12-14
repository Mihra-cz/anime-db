import codecs
import csv
from datetime import date
from io import StringIO
import re

import pytest
from sqlalchemy import event

from app.completeness import completeness_inventory
from app.external_subtitle_compatibility import build_video_external_subtitle_states
from app.hierarchy_authority import activate_manual_hierarchy_snapshot
from app.media_check import build_media_check_evaluation
from app.models import (
    CatalogTitle, ExternalSubtitle, ExternalSubtitleCompatibility, InternalSubtitle, Video, VideoVariantGroup,
)
from app.numbering import recalculate_title_numbering, set_title_numbering
from test_completeness import NOW, add_video, make_title
from test_completeness_d2 import docket


EXPORT = "/catalog/export.csv"
COLUMNS = (
    "Anime", "Sezóny", "Části / Cour", "Epizody", "Filmy", "Doplňky",
    "CZ/SK titulky (%)", "CZ/SK hardsub (%)", "CZ/SK celkem (%)",
)


def download(client):
    response = client.get(EXPORT)
    assert response.status_code == 200
    return list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"), newline=""), delimiter=";"))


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
    assert tuple(rows[0]) == COLUMNS
    assert {row["Anime"] for row in rows} == {'Příběh; "夜"\nDalší', "'=1+1"}
    client.post("/preferences/title-name", data={"preference": "english"}, follow_redirects=False)
    assert {row["Anime"] for row in download(client)} == {"English title", "'=1+1"}
    assert statements
    assert db.read_bytes() == before


def add_tracks(video, *languages):
    video.internal_subtitles = [
        InternalSubtitle(stream_index=index, normalized_language=language)
        for index, language in enumerate(languages, 1)
    ]
    return video


def add_external(video, name, language, status, *, manual_language=None):
    video.external_subtitle_compatibilities.append(ExternalSubtitleCompatibility(
        external_subtitle=ExternalSubtitle(
            relative_path=f"Synthetic/{name}.ass", codec="ass",
            normalized_language=language, manual_language=manual_language,
        ),
        status=status,
        match_method="filename" if status == "automatic_match" else "manual",
        verified_at=None if status == "automatic_match" else NOW,
    ))


def test_one_collection_uses_effective_seasons_and_logical_video_counts(docket):
    _, client, sessions = docket
    with sessions.begin() as session:
        season = make_title(session, name="Anime", season=1, expected=9)
        tv = VideoVariantGroup(catalog_title=season, manual_label="TV")
        bd = VideoVariantGroup(catalog_title=season, manual_label="BD")
        primary = add_video(season, "TV/S01E01.mkv", 1, video_variant_group=tv, media_part_number=1)
        session.add_all([
            primary,
            add_video(season, "TV/segment/S01E01.mkv", 1, video_variant_group=tv, media_part_number=2),
            add_video(season, "BD/S01E01.mkv", 1, video_variant_group=bd),
            add_video(season, "Copy/S01E01.mkv", 1, duplicate_of=primary),
        ])
        for part in (1, 2):
            cour = make_title(session, name=f"Arc {part}", collection=season.collection,
                              kind="cour", season=9, part=part, expected=5)
            activate_manual_hierarchy_snapshot(
                cour, part_type="cour", season_number=2, part_number=part,
                season_label=None, sort_order=None, verified_at=NOW,
            )
            set_title_numbering(cour, "part_local", 0)
            video = add_video(cour, "E01.mkv")
            session.add(video)
            recalculate_title_numbering(cour, [video])
        film = make_title(session, name="Film", collection=season.collection, kind="film",
                          season=None, confirmed=False)
        film.relative_root_path += "/Film"
        session.add_all(
            add_tracks(add_video(film, f"Disk {number}.mkv", media_part_number=number,
                                 content_type_manual="film"), "cs")
            for number in (1, 2)
        )
        ova = make_title(session, name="OVA", collection=season.collection, kind="ova",
                         season=None, expected=7)
        ova.metadata_record.format = "OVA"
        ova.relative_root_path += "/OVA"
        primary_ova = add_video(ova, "TV/OVA01.mkv", video_variant_group=VideoVariantGroup(
            catalog_title=ova, manual_label="TV",
        ))
        session.add_all([
            primary_ova, add_video(ova, "Copy/OVA01.mkv", duplicate_of=primary_ova),
            add_video(ova, "BD/OVA01.mkv", video_variant_group=VideoVariantGroup(
                catalog_title=ova, manual_label="BD",
            )),
        ])
        for kind in ("special", "bonus"):
            extra = make_title(session, name=kind, collection=season.collection,
                               season=1, kind=kind, confirmed=False)
            extra.relative_root_path += "/" + kind
            session.add(add_video(extra, "Disk.mkv", content_type_manual=kind))
        for kind in ("op", "ed", "cm"):
            session.add(add_tracks(add_video(extra, f"{kind}.mkv", content_type_manual=kind), "sk"))

    with sessions() as session:
        completeness = completeness_inventory(session, "romaji")
        assert sum(part.available for part in completeness) == 3
    assert download(client) == [dict(zip(COLUMNS, (
        "Anime Romaji", "2", "2", "3", "1", "3", "14,3", "0,0", "14,3",
    )))]


def test_coverage_uses_media_facts_and_checks_every_segment_of_one_variant(docket):
    _, client, sessions = docket
    with sessions.begin() as session:
        title = make_title(session, expected=7)
        tv = VideoVariantGroup(catalog_title=title, manual_label="TV")
        bd = VideoVariantGroup(catalog_title=title, manual_label="BD")

        both = add_tracks(add_video(title, "E01.mkv", 1, manual_hardsub_cs=True), "ja")
        both.internal_subtitles[0].manual_language = "sk"
        add_external(both, "confirmed", "en", "confirmed_compatible", manual_language="cs")
        automatic = add_video(title, "E02.mkv", 2, czsk_availability_manual="unavailable")
        add_external(automatic, "automatic", "sk", "automatic_match")
        incompatible = add_video(title, "TV/E03.mkv", 3, video_variant_group=tv)
        add_external(incompatible, "incompatible", "cs", "confirmed_incompatible")
        candidate = add_tracks(add_video(title, "BD/E03.mkv", 3, video_variant_group=bd), "cs")
        candidate.internal_subtitles[0].manual_language = "ja"
        session.add_all([both, automatic, incompatible, candidate])

        for variant in (tv, bd):
            for segment in (1, 2):
                has_translation = (variant, segment) in ((tv, 1), (bd, 2))
                video = add_video(title, f"{variant.manual_label}/{segment}/E04.mkv", 4,
                                  video_variant_group=variant, media_part_number=segment,
                                  manual_hardsub_sk=has_translation)
                if has_translation:
                    add_tracks(video, "sk")
                session.add(video)

        first = add_tracks(add_video(title, "1/E05.mkv", 5, media_part_number=1), "cs")
        second = add_video(title, "2/E05.mkv", 5, media_part_number=2)
        add_external(second, "segment", "sk", "automatic_match")
        hardsub = add_video(title, "E06.mkv", 6, manual_hardsub_sk=True, manual_hardsub_verified_at=NOW)
        mixed_sub = add_tracks(add_video(title, "1/E07.mkv", 7, media_part_number=1), "cs")
        mixed_hard = add_video(title, "2/E07.mkv", 7, media_part_number=2, manual_hardsub_cs=True)
        session.add_all([first, second, hardsub, mixed_sub, mixed_hard])
        session.flush()
        title_id, candidate_id, both_id = title.id, candidate.id, both.id

    with sessions() as session:
        videos = session.get(CatalogTitle, title_id).videos
        by_id = {video.id: video for video in videos}
        states = build_video_external_subtitle_states(videos)
        check = build_media_check_evaluation(by_id[candidate_id], external_subtitle_state=states[candidate_id])
        assert check.has_unknown_cs_sk_candidate
        assert not check.factual.has_cs_or_sk
        legacy = by_id[both_id]
        assert legacy.manual_hardsub_verified_at is None
        check = build_media_check_evaluation(legacy)
        assert check.factual.internal_subtitle_languages == {"sk"}
        assert check.factual.hardsub_languages == {"cs"}

    row, = download(client)
    assert row["Epizody"] == "7"
    assert (row["CZ/SK titulky (%)"], row["CZ/SK hardsub (%)"], row["CZ/SK celkem (%)"]) == (
        "42,9", "28,6", "57,1",
    )


def test_standalone_title_and_zero_denominator_do_not_create_fictional_anime(docket):
    _, client, sessions = docket
    with sessions.begin() as session:
        standalone = CatalogTitle(
            local_title="Samostatné anime", normalized_local_title="samostatné anime",
            relative_root_path="private/location", part_type="season", season_number=1,
        )
        session.add_all([standalone, add_tracks(add_video(standalone, "E01.mkv", 1), "cs")])
        technical = make_title(session, name="Technické", kind="bonus", season=None, confirmed=False)
        session.add(add_tracks(add_video(technical, "Opening.mkv", content_type_manual="op"), "cs"))
        session.add(Video(
            relative_path="private/unknown.mkv", filename="unknown.mkv", root_folder="private",
            size=1, mtime_ns=1,
        ))

    rows = download(client)
    assert rows == [
        dict(zip(COLUMNS, ("Samostatné anime", "1", "0", "1", "0", "0", "100,0", "0,0", "100,0"))),
        dict(zip(COLUMNS, ("Technické", "0", "0", "0", "0", "0", "", "", ""))),
    ]


def test_film_with_two_variants_of_one_confirmed_identity_counts_once(docket):
    _, client, sessions = docket
    with sessions.begin() as session:
        film = make_title(session, name="Film", kind="film", season=None, confirmed=False)
        archived = add_video(
            film, "Archive.mkv", content_type_manual="film", episode_number_manual_override=1,
            video_variant_group=VideoVariantGroup(catalog_title=film, manual_label="Archive"),
        )
        translated = add_tracks(add_video(
            film, "Release.mkv", content_type_manual="film", episode_number_manual_override=1,
            video_variant_group=VideoVariantGroup(catalog_title=film, manual_label="Release"),
        ), "cs")
        copy = add_video(
            film, "Copy.mkv", content_type_manual="film", episode_number_manual_override=1,
            duplicate_of=archived,
        )
        session.add_all([archived, translated, copy])

    assert download(client) == [
        dict(zip(COLUMNS, ("Film", "0", "0", "0", "1", "0", "100,0", "0,0", "100,0"))),
    ]


@pytest.mark.parametrize(("kind", "film_count", "extra_count"), [
    ("film", "", "1"),
    ("ova", "1", ""),
])
def test_ambiguous_variants_leave_count_and_coverage_blank(docket, kind, film_count, extra_count):
    _, client, sessions = docket
    with sessions.begin() as session:
        season = make_title(session, expected=1)
        session.add(add_tracks(add_video(season, "E01.mkv", 1), "sk"))
        ambiguous = make_title(session, name="Ambiguous", collection=season.collection,
                               kind=kind, season=None, confirmed=False)
        for label in ("Archive", "Release"):
            session.add(add_video(
                ambiguous, f"{label}.mkv", content_type_manual=kind,
                video_variant_group=VideoVariantGroup(catalog_title=ambiguous, manual_label=label),
            ))
        other_kind = "ova" if kind == "film" else "film"
        known = make_title(session, name="Known", collection=season.collection,
                           kind=other_kind, season=None, confirmed=False)
        session.add(add_tracks(add_video(known, "Known.mkv", content_type_manual=other_kind), "cs"))

    assert download(client) == [
        dict(zip(COLUMNS, ("Synthetic Romaji", "1", "0", "1", film_count, extra_count, "", "", ""))),
    ]


@pytest.mark.parametrize(("effective_numbers", "season_count"), [
    ((None,), "1"),
    ((None, None), ""),
    ((1, None), ""),
])
def test_season_counts_follow_effective_numbering(docket, effective_numbers, season_count):
    _, client, sessions = docket
    with sessions.begin() as session:
        first = make_title(session, name="Seasons", season=9, confirmed=False)
        for index, number in enumerate(effective_numbers):
            title = first if index == 0 else make_title(
                session, name="Sibling", season=10, collection=first.collection, confirmed=False,
            )
            activate_manual_hierarchy_snapshot(
                title, part_type="season", season_number=number, part_number=None,
                season_label=None, sort_order=None, verified_at=NOW,
            )
        session.add(add_tracks(add_video(first, "E01.mkv", 1), "cs"))

    assert download(client) == [
        dict(zip(COLUMNS, ("Seasons", season_count, "0", "1", "0", "0", "100,0", "0,0", "100,0"))),
    ]


def test_generic_title_marks_season_count_unknown_with_or_without_numbered_season(docket):
    _, client, sessions = docket
    with sessions.begin() as session:
        generic = CatalogTitle(
            local_title="Generic", normalized_local_title="generic",
            relative_root_path="Anime/Generic", part_type="title",
        )
        session.add_all([generic, add_tracks(add_video(generic, "E01.mkv", 1), "cs")])

        season = make_title(session, name="Mixed", season=1, expected=1)
        session.add(add_tracks(add_video(season, "E01.mkv", 1), "cs"))
        make_title(session, name="Fallback", collection=season.collection,
                   kind="title", season=None, confirmed=False)

    assert download(client) == [
        dict(zip(COLUMNS, ("Generic", "", "0", "1", "0", "0", "100,0", "0,0", "100,0"))),
        dict(zip(COLUMNS, ("Mixed Romaji", "", "0", "1", "0", "0", "100,0", "0,0", "100,0"))),
    ]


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
    assert [row["Anime"] for row in rows] == [f"Anime {n} Romaji" for n in range(1, 16)]
    assert len(statements) == small
