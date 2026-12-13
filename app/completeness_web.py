"""Completeness views and explicit, scope-checked decision submissions."""
from contextlib import contextmanager
import sqlite3
from urllib.parse import urlencode, urlsplit

from fastapi import Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import selectinload

from .catalog import normalize_search_query
from .completeness import CompletenessRow, load_completeness_page, load_completeness_title
from .completeness_decisions import (
    COLLECTION_DECISIONS, EPISODE_DECISIONS, active_coverage_reservation, authorities_installed,
    collection_authority, decisions_installed, load_collection_decisions, load_episode_decisions,
    revoke_authority, save_authority, save_decision,
)
from .maintenance import MaintenanceStopped, writer_admission
from .metadata.link_lifecycle import active_primary_external_link_clause
from .models import CatalogCollection, CatalogTitle


EPISODES_PER_PAGE = 50
STATUS_LABELS = {
    "complete": ("Kompletní", "success"),
    "incomplete": ("Nekompletní", "error"),
    "review": ("K ověření", "warning"),
}


def _index_url(q: str, page: int | None, missing_page: int = 1) -> str:
    params: dict[str, str | int] = {"q": normalize_search_query(q)}
    if page is not None:
        params["page"] = max(page, 1)
    if missing_page > 1:
        params["missing_page"] = missing_page
    return "/completeness?" + urlencode(params)


def _editor_url(
    title_id: int, q: str, page: int, episode_page: int = 1, missing_page: int = 1,
) -> str:
    params = {"q": normalize_search_query(q), "page": max(page, 1), "episode_page": max(episode_page, 1)}
    if missing_page > 1:
        params["missing_page"] = missing_page
    return f"/completeness/titles/{title_id}/episodes?" + urlencode(params)


def _episode_page(row: CompletenessRow, page: int) -> tuple[int, int, tuple[int, ...]]:
    pages = max(1, (row.missing_count + EPISODES_PER_PAGE - 1) // EPISODES_PER_PAGE)
    page = min(max(1, page), pages)
    offset = (page - 1) * EPISODES_PER_PAGE
    numbers: list[int] = []
    for gap in row.missing_ranges or ():
        if offset >= len(gap):
            offset -= len(gap)
            continue
        numbers.extend(gap[offset:offset + EPISODES_PER_PAGE - len(numbers)])
        if len(numbers) == EPISODES_PER_PAGE:
            break
        offset = 0
    return page, pages, tuple(numbers)


def _require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    try:
        if origin:
            supplied, actual = urlsplit(origin), urlsplit(str(request.url))
            if (supplied.scheme, supplied.netloc) != (actual.scheme, actual.netloc):
                raise ValueError("foreign origin")
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise ValueError("cross-site request")
    except ValueError as exc:
        raise HTTPException(403, "Požadavek musí pocházet ze stejného webu.") from exc


def install_completeness_routes(app, templates, sessions, engine, preference):
    def load_row(session, request, title_id):
        # SQLite integer keys are signed 64-bit, including invalid URL inputs.
        if not 1 <= title_id < 2**63:
            raise HTTPException(404, "Část nebyla nalezena.")
        row = load_completeness_title(session, title_id, preference(request))
        if row is None:
            raise HTTPException(404, "Část nebyla nalezena.")
        return row

    @contextmanager
    def write_session(request, installed=decisions_installed):
        _require_same_origin(request)
        try:
            # Only SQLite rows change. Production exclusion of V6/V7 file work is the
            # runtime.lock this app process holds; a configured gate adds its lease.
            with writer_admission(engine), sessions.begin() as session:
                if not installed(session):
                    raise HTTPException(503, "Úložiště rozhodnutí čeká na offline migraci.")
                yield session
        except MaintenanceStopped as exc:
            raise HTTPException(503, "Zápis není během údržby dostupný.") from exc
        except OperationalError as exc:
            code = getattr(exc.orig, "sqlite_errorcode", None)
            if code is not None and (code & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise HTTPException(409, "Katalog se souběžně změnil. Obnovte stránku.") from exc
            raise

    @app.get("/completeness", response_class=HTMLResponse)
    def completeness(request: Request, q: str = "", page: int | None = None, missing_page: int = 1):
        with sessions() as session:
            result = load_completeness_page(
                session, query=q, page=page or 1, missing_page=missing_page, preference=preference(request),
            )
            installed = decisions_installed(session)
            human_installed = authorities_installed(session)
            decisions = load_collection_decisions(
                session, {row.collection_id: row.collection_authority for row in result.rows},
            ) if installed else {}
        return templates.TemplateResponse(request, "completeness.html", {
            "result": result,
            "rows": result.rows,
            "status_labels": STATUS_LABELS,
            "decisions_installed": installed,
            "authorities_installed": human_installed,
            "collection_decisions": decisions,
            "collection_options": COLLECTION_DECISIONS,
            "episode_editor_url": _editor_url,
            "other_open": page is not None,
            "other_page_url": lambda number: _index_url(result.query, number, result.missing.page) + "#other-parts",
            "missing_page_url": lambda number: _index_url(result.query, result.other.page if page is not None else None, number) + "#missing-episodes",
        })

    @app.get("/completeness/titles/{title_id}/episodes", response_class=HTMLResponse)
    def episode_editor(
        request: Request, title_id: int, q: str = "", page: int = 1,
        episode_page: int = 1, missing_page: int = 1,
    ):
        with sessions() as session:
            row = load_row(session, request, title_id)
            installed = decisions_installed(session)
            current, total, numbers = _episode_page(row, episode_page)
            decisions = load_episode_decisions(
                session, collection_id=row.collection_id, title_id=title_id, authority=row.authority,
                numbers=numbers,
            ) if installed and row.authority else {}
        return templates.TemplateResponse(request, "completeness_episodes.html", {
            "row": row, "numbers": numbers, "decisions": decisions,
            "options": EPISODE_DECISIONS, "status_labels": STATUS_LABELS,
            "decisions_installed": installed, "q": normalize_search_query(q), "page": max(1, page),
            "episode_page": current, "total_pages": total, "missing_page": max(1, missing_page),
            "back_url": _index_url(q, page, missing_page),
            "previous_url": _editor_url(title_id, q, page, current - 1, missing_page) if current > 1 else None,
            "next_url": _editor_url(title_id, q, page, current + 1, missing_page) if current < total else None,
        })

    @app.post("/completeness/titles/{title_id}/authority")
    def decide_authority(
        request: Request, title_id: int, action: str = Form(...), authority: str = Form(...),
        reason: str = Form(""), supplementary: str = Form(""), decision_id: int = Form(0),
        q: str = Form(""), page: int = Form(1), missing_page: int = Form(1),
    ):
        reason = reason.strip()
        if action not in {"manual", "automatic", "cover", "revoke"} or (
            action == "manual" and not 1 <= len(reason) <= 300
        ):
            raise HTTPException(400, "Vyberte platný stav a pro ruční potvrzení uveďte důvod.")
        with write_session(request, authorities_installed) as session:
            row = load_row(session, request, title_id)
            if row.authority_token is None or row.authority_token != authority:
                raise HTTPException(409, "Rozsah této části se změnil. Obnovte stránku.")
            owner = (row.collection_id, title_id)
            if action == "revoke":
                if not any(item.id == decision_id for item in (*row.coverage, *row.stale_authorities)):
                    raise HTTPException(409, "Rozhodnutí už není dostupné pro tuto část.")
                revoke_authority(session, decision_id=decision_id, owner=owner)
            elif action == "cover":
                choice = next((item for item in row.coverage_choices if item.authority == supplementary), None)
                if choice is None:
                    raise HTTPException(409, "Vybraný doplněk už nemá potvrditelnou identitu.")
                reservation = active_coverage_reservation(session, choice.key)
                if reservation is not None:
                    previous_id, previous_collection, previous_title = reservation
                    previous_owner = (previous_collection, previous_title)
                    if previous_owner != owner:
                        previous = load_completeness_title(session, previous_title, preference(request))
                        if previous is not None and previous.collection_id == previous_collection and any(
                            item.id == previous_id for item in previous.coverage
                        ):
                            raise HTTPException(409, "Tento doplněk už má potvrzení u jiné části.")
                        revoke_authority(session, decision_id=previous_id, owner=previous_owner)
                if not any(item.key == choice.key for item in row.coverage) and (
                    row.standard_expected is None
                    or row.standard_expected - 1 < max(1, row.highest_standard)
                ):
                    raise HTTPException(409, "Doplňkové pokrytí by bylo v rozporu se standardním rozsahem.")
                save_authority(
                    session, owner=owner, parent_authority=authority,
                    subject_key=choice.key, subject_authority=choice.authority,
                )
            else:
                save_authority(
                    session, owner=owner, parent_authority=authority,
                    reason=reason if action == "manual" else None,
                )
        return RedirectResponse(_index_url(q, page, missing_page), status_code=303)

    @app.post("/completeness/titles/{title_id}/episodes")
    def decide_episode(
        request: Request, title_id: int, number: int = Form(...),
        state: str = Form(...), authority: str = Form(...), q: str = Form(""),
        page: int = Form(1), episode_page: int = Form(1), missing_page: int = Form(1),
    ):
        if state not in EPISODE_DECISIONS or number <= 0:
            raise HTTPException(400, "Neplatné číslo epizody nebo pracovní stav.")
        with write_session(request) as session:
            row = load_row(session, request, title_id)
            if row.authority != authority or not any(number in gap for gap in row.missing_ranges or ()):
                raise HTTPException(409, "Epizoda už v tomto rozsahu není jednoznačně chybějící. Obnovte stránku.")
            save_decision(
                session, collection_id=row.collection_id, title_id=row.title_id,
                episode_number=number, authority=authority, state=state,
            )
        # The path uses the catalogue row just validated in this transaction,
        # never the submitted path value; user input stays in the query string.
        return RedirectResponse(_editor_url(row.title_id, q, page, episode_page, missing_page), status_code=303)

    @app.post("/completeness/collections/{collection_id}/decision")
    def decide_collection(
        request: Request, collection_id: int, state: str = Form(...),
        authority: str = Form(...), q: str = Form(""), page: int = Form(1), missing_page: int = Form(1),
    ):
        if state not in COLLECTION_DECISIONS:
            raise HTTPException(400, "Neplatné rozhodnutí kolekce.")
        if not 1 <= collection_id < 2**63:
            raise HTTPException(404, "Kolekce nebyla nalezena.")
        with write_session(request) as session:
            collection = session.scalar(select(CatalogCollection).where(
                CatalogCollection.id == collection_id,
            ).options(selectinload(CatalogCollection.titles).joinedload(
                CatalogTitle.external_links.and_(active_primary_external_link_clause()),
            )))
            if collection is None:
                raise HTTPException(404, "Kolekce nebyla nalezena.")
            if collection_authority(collection) != authority:
                raise HTTPException(409, "Identita kolekce se změnila. Obnovte stránku.")
            save_decision(
                session, collection_id=collection_id, title_id=0,
                episode_number=0, authority=authority, state=state,
            )
        return RedirectResponse(_index_url(q, page, missing_page), status_code=303)
