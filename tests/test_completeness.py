from datetime import datetime, timezone

import pytest
from sqlalchemy import event
from starlette.testclient import TestClient

from app.config import Settings
from app.database import Base
from app.hierarchy_authority import activate_manual_hierarchy_snapshot
from app.main import create_app
from app.models import (
    CatalogCollection, CatalogTitle, ExternalSubtitle, ExternalSubtitleCompatibility,
    ExternalTitleLink, InternalSubtitle, ManualSplitRuleVideo, MetadataCandidate, TitleMetadata, Video,
    VideoVariantGroup,
)
from app.numbering import recalculate_title_numbering, set_title_numbering


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def web(tmp_path):
    app = create_app(Settings(
        anime_path=tmp_path / "synthetic-media",
        database_url=f"sqlite:///{tmp_path / 'completeness.db'}",
        metadata_artwork_directory=tmp_path / "artwork",
        metadata_download_artwork=False,
    ))
    with app.state.sessions() as session:
        Base.metadata.create_all(session.get_bind())
    return TestClient(app), app.state.sessions


def make_title(
    session, *, name="Synthetic", kind="season", season=2, part=None,
    collection=None, expected=12, external_id=None, confirmed=True,
):
    if collection is None:
        collection = CatalogCollection(
            local_title=name, normalized_local_title=name.casefold(),
            relative_root_path=f"Anime/{name}",
        )
    external_id = external_id or f"{name}-{season}-{part}"
    title = CatalogTitle(
        collection=collection, local_title=name, normalized_local_title=name.casefold(),
        relative_root_path=f"{collection.relative_root_path}/{season}-{part}",
        part_type=kind, season_number=season, part_number=part,
        metadata_status="linked_manual" if confirmed else "candidates_available",
    )
    if confirmed:
        title.external_links.append(ExternalTitleLink(
            provider="anilist", external_id=external_id, lifecycle_state="active",
            match_method="manual_search", is_primary=True, is_manual=True, verified_at=NOW,
        ))
        title.metadata_record = TitleMetadata(
            display_title=name, title_romaji=f"{name} Romaji", title_english=f"{name} English",
            metadata_provider="anilist", metadata_external_id=external_id,
            episode_count=expected, format="TV", status="FINISHED",
        )
    session.add(title)
    return title


def add_video(title, filename, number=None, **fields):
    return Video(
        catalog_title=title, catalog_collection=title.collection,
        relative_path=f"{title.relative_root_path}/{filename}",
        filename=filename.rsplit("/", 1)[-1],
        root_folder="Anime", size=1, mtime_ns=1,
        file_type="episode", season_episode_number=number, **fields,
    )


def page(client, **params):
    response = client.get("/completeness", params=params)
    assert response.status_code == 200
    return response


def test_confirmed_season_shows_e07_in_navigation_and_links(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session)
        session.add_all(
            add_video(title, f"S02E{number:02d}.mkv", number)
            for number in range(1, 13) if number != 7
        )
        session.flush()
        title_id = title.id
    response = page(client)
    row, = response.context["rows"]
    assert row.scope == "S2"
    assert row.expected == 12
    assert row.available == 11
    assert row.missing == ("E07",)
    assert not row.review
    assert "Synthetic Romaji" in response.text
    assert "E07" in response.text
    assert 'href="/completeness"' in client.get("/").text
    assert f'href="/titles/{title_id}"' in response.text
    assert f'href="/media-check/titles/{title_id}"' in response.text
    client.post("/preferences/title-name", data={"preference": "english", "return_to": "/completeness"})
    assert "Synthetic English" in page(client).text
    assert client.post("/completeness").status_code == 405


def test_variant_and_confirmed_secondary_fold_and_bonus_cannot_fill_gap(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        tv = VideoVariantGroup(catalog_title=title, manual_label="TV")
        bd = VideoVariantGroup(catalog_title=title, manual_label="BD")
        primary = add_video(title, "TV/S02E01.mkv", 1, video_variant_group=tv)
        session.add_all([
            primary,
            add_video(title, "Copy/S02E01.mkv", 1, duplicate_of=primary),
            add_video(title, "BD/S02E01.mkv", 1, video_variant_group=bd),
            add_video(title, "S02E02.mkv", 2, content_type_manual="bonus"),
        ])
    row, = page(client).context["rows"]
    assert row.available == 1
    assert row.missing == ("E02",)


@pytest.mark.parametrize(
    ("parts", "available", "missing"),
    [((1, 2), 1, ("E01",)), ((1, 3), 0, None), ((2,), 0, None), ((1,), 0, None)],
)
def test_media_parts_count_only_as_complete_representation(web, parts, available, missing):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.add_all(
            add_video(title, f"Segment {part}/S02E02.mkv", 2, media_part_number=part)
            for part in parts
        )
    row, = page(client).context["rows"]
    assert row.available == available
    assert row.missing == missing
    assert bool(row.review) == (missing is None)


def test_confirmed_part_uses_part_local_numbers_and_manual_hierarchy(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, season=9, expected=3)
        activate_manual_hierarchy_snapshot(
            title, part_type="part", season_number=2, part_number=2,
            season_label=None, sort_order=None, verified_at=NOW,
        )
        set_title_numbering(title, "part_local", 12)
        videos = [
            add_video(title, "S09E13.mkv"),
            add_video(title, "S09E19.mkv", episode_number_manual_override=3),
        ]
        session.add_all(videos)
        recalculate_title_numbering(title, videos)
    row, = page(client).context["rows"]
    assert row.scope == "S2 · Part 2"
    assert row.available == 2
    assert row.missing == ("E02",)
    assert not row.review


@pytest.mark.parametrize("evidence", ["candidate", "stale", "part-unknown", "conflict", "foreign", "releasing"])
def test_uncertain_metadata_or_scope_never_lists_missing(web, evidence):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(
            session, expected=3, kind="part" if evidence == "part-unknown" else "season",
            part=2 if evidence == "part-unknown" else None, confirmed=evidence != "candidate",
        )
        session.add(add_video(title, "S02E01.mkv", 1))
        if evidence == "candidate":
            title.metadata_candidates.append(MetadataCandidate(
                provider="anilist", external_id="candidate",
                candidate_title="A guess", candidate_episode_count=3, match_score=1,
            ))
        elif evidence == "stale":
            title.metadata_record.metadata_external_id = "old-provider-id"
        elif evidence == "conflict":
            title.collection.hierarchy_status = "conflict"
        elif evidence == "foreign":
            title.metadata_record.format = "OVA"
        elif evidence == "releasing":
            title.metadata_record.status = "RELEASING"
    row, = page(client).context["rows"]
    assert row.available == 1
    assert row.expected == (3 if evidence == "releasing" else None)
    assert row.missing is None
    assert row.review


def test_overlapping_season_and_part_cannot_reuse_one_provider_count(web):
    client, sessions = web
    with sessions.begin() as session:
        season = make_title(session, expected=3, external_id="same-scope")
        part = make_title(
            session, kind="part", part=2, expected=3,
            collection=season.collection, external_id="same-scope",
        )
        set_title_numbering(part, "part_local", 0)
        session.add_all([add_video(season, "S02E01.mkv", 1), add_video(part, "S02E02.mkv", 2)])
    rows = page(client).context["rows"]
    assert len(rows) == 2
    assert all(row.review and row.expected is None and row.missing is None for row in rows)


@pytest.mark.parametrize("evidence", ["unnumbered", "collision", "stale-duplicate", "out-of-range", "unassigned"])
def test_ambiguous_identity_routes_to_review_and_suppresses_missing(web, evidence):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=4)
        primary = add_video(title, "S02E01.mkv", 1)
        if evidence == "unnumbered":
            second = add_video(title, "Unclear.mkv")
        elif evidence == "collision":
            second = add_video(title, "Copy/S02E01.mkv", 1)
        elif evidence == "stale-duplicate":
            second = add_video(title, "S02E03.mkv", 3, duplicate_of=primary)
        elif evidence == "unassigned":
            second = add_video(title, "S02E03.mkv", 3)
            second.catalog_title = None
        else:
            second = add_video(title, "S02E08.mkv", 8)
        session.add_all([primary, second])
        session.flush()
        collection_id = title.collection.id
    response = page(client)
    row, = response.context["rows"]
    assert row.missing is None
    assert row.review
    assert f'href="/hierarchy-review/{collection_id}' in response.text


def test_czsk_facts_keep_missing_video_separate_from_unknown_language(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=6)
        manual_track = add_video(title, "S02E01.mkv", 1)
        manual_track.internal_subtitles.append(InternalSubtitle(
            stream_index=0, codec="srt", language="und",
            normalized_language="unknown", manual_language="sk",
        ))
        external_track = add_video(title, "S02E02.mkv", 2)
        external_track.external_subtitle_compatibilities.append(ExternalSubtitleCompatibility(
            status="confirmed_compatible", match_method="manual", verified_at=NOW,
            external_subtitle=ExternalSubtitle(
                relative_path="Anime/Synthetic/E02.srt", codec="srt",
                language="en", normalized_language="en", manual_language="cs",
            ),
        ))
        unknown_track = add_video(title, "S02E03.mkv", 3)
        unknown_track.internal_subtitles.append(InternalSubtitle(
            stream_index=0, codec="srt", language="und", normalized_language="unknown",
        ))
        session.add_all([
            manual_track, external_track, unknown_track,
            add_video(title, "S02E04.mkv", 4, czsk_availability_manual="unavailable"),
            add_video(title, "S02E05.mkv", 5, manual_hardsub_cs=True),
        ])
    row, = page(client).context["rows"]
    assert row.available == 5
    assert row.missing == ("E06",)
    assert row.czsk_available == 3
    assert row.czsk_missing == 1
    assert row.czsk_uncertain == 1


def test_page_is_read_only_searchable_paginated_and_has_no_row_queries(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, name="Needle", expected=1)
        session.add(add_video(title, "S02E01.mkv", 1))

    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement.lstrip().split()[0].upper())

    with sessions() as session:
        engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        page(client)
        initial_count = len(statements)
        with sessions.begin() as session:
            for index in range(60):
                title = make_title(session, name=f"Series {index:02d}", expected=1)
                session.add(add_video(title, "S02E01.mkv", 1))
        statements.clear()
        first = page(client)
        assert len(statements) <= initial_count + 1
        assert set(statements) == {"SELECT"}
        second = page(client, page=2)
        assert "Needle Romaji" in first.text and "Needle Romaji" not in second.text
        assert "Series 59 Romaji" in second.text
        filtered = page(client, q="NEEDLE", page=99)
        assert len(filtered.context["rows"]) == 1
        assert "Needle Romaji" in filtered.text
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_distinct_parts_in_same_season_have_independent_episode_ranges(web):
    client, sessions = web
    with sessions.begin() as session:
        first = make_title(session, kind="part", part=1, expected=2)
        second = make_title(session, kind="part", part=2, expected=3, collection=first.collection)
        set_title_numbering(first, "part_local", 0)
        set_title_numbering(second, "part_local", 12)
        session.add_all([add_video(first, "S02E02.mkv", 2), add_video(second, "S02E13.mkv", 1)])
    first, second = page(client).context["rows"]
    assert (first.scope, first.expected, first.missing) == ("S2 · Part 1", 2, ("E01",))
    assert (second.scope, second.expected, second.missing) == ("S2 · Part 2", 3, ("E02–E03",))


def test_same_provider_record_in_different_seasons_requires_review(web):
    client, sessions = web
    with sessions.begin() as session:
        first = make_title(session, season=1, expected=2, external_id="reused")
        second = make_title(
            session, season=2, expected=2, external_id="reused", collection=first.collection,
        )
        session.add_all([add_video(first, "S01E01.mkv", 1), add_video(second, "S02E01.mkv", 1)])
    assert all(
        row.expected is None and row.missing is None and row.metadata_review
        for row in page(client).context["rows"]
    )


def test_compatible_czsk_tracks_cannot_be_combined_across_variants(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=1)
        tv = VideoVariantGroup(catalog_title=title, manual_label="TV")
        bd = VideoVariantGroup(catalog_title=title, manual_label="BD")
        session.add_all([
            add_video(title, "TV/A/S02E01.mkv", 1, media_part_number=1,
                      video_variant_group=tv, manual_hardsub_cs=True),
            add_video(title, "TV/B/S02E01.mkv", 1, media_part_number=2,
                      video_variant_group=tv),
            add_video(title, "BD/A/S02E01.mkv", 1, media_part_number=1,
                      video_variant_group=bd),
            add_video(title, "BD/B/S02E01.mkv", 1, media_part_number=2,
                      video_variant_group=bd, manual_hardsub_sk=True),
        ])
    row, = page(client).context["rows"]
    assert row.available == 1
    assert row.missing == ()
    assert row.czsk_missing == 1
    assert row.czsk_available == 0


def test_unscoped_sibling_with_a_standard_video_blocks_missing_claim(web):
    client, sessions = web
    with sessions.begin() as session:
        season = make_title(session, expected=2)
        unresolved = make_title(
            session, name="Unresolved", kind="title", season=None,
            collection=season.collection, confirmed=False,
        )
        session.add_all([
            add_video(season, "S02E01.mkv", 1),
            add_video(unresolved, "02.mkv", 2),
        ])
    season, unresolved = page(client).context["rows"]
    assert season.available == 1
    assert season.missing is None and season.hierarchy_review
    assert unresolved.expected is None and unresolved.hierarchy_review


def test_unconfirmed_offset_cannot_turn_filename_episodes_into_missing_ones(web):
    client, sessions = web
    with sessions.begin() as session:
        first = make_title(session, season=1, expected=6)
        second = make_title(
            session, season=2, expected=12, collection=first.collection,
        )
        videos = [add_video(second, f"S02E{number:02d}.mkv") for number in range(7, 13)]
        session.add_all(videos)
        recalculate_title_numbering(second, videos, known_preceding_episodes=6)

    row, = page(client, q="S2").context["rows"]
    assert row.expected == 12
    assert row.missing is None and row.hierarchy_review


def test_manual_split_disagreement_requires_review_for_source_and_target(web):
    client, sessions = web
    with sessions.begin() as session:
        first = make_title(session, season=1, expected=2)
        second = make_title(session, season=2, expected=2, collection=first.collection)
        selected = add_video(first, "02.mkv", 2)
        second.manual_split_rule_videos.append(ManualSplitRuleVideo(video=selected))
        session.add_all([add_video(first, "01.mkv", 1), add_video(second, "01.mkv", 1), selected])

    first, second = page(client).context["rows"]
    assert first.missing is None and first.hierarchy_review
    assert second.missing is None and second.hierarchy_review


def test_duplicate_link_with_distinct_media_parts_requires_review(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        second = add_video(title, "Segment 2/S02E01.mkv", 1, media_part_number=2)
        session.add_all([
            add_video(title, "Segment 1/S02E01.mkv", 1, media_part_number=1),
            second,
            add_video(title, "Segment 3/S02E01.mkv", 1, media_part_number=3, duplicate_of=second),
        ])
    row, = page(client).context["rows"]
    assert row.available == 0
    assert row.missing is None and row.hierarchy_review


def test_sparse_out_of_range_number_requires_review_without_expanding_gap(web):
    client, sessions = web
    with sessions.begin() as session:
        title = make_title(session, expected=2)
        session.add_all([
            add_video(title, "01.mkv", 1),
            add_video(title, "Unclear.mkv", 2_000_000_000),
        ])
    row, = page(client).context["rows"]
    assert row.expected == 2
    assert row.missing is None and row.hierarchy_review
