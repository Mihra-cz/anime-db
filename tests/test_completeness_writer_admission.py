"""Completeness decisions use the shared SQLite writer path, never the V6 history."""
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import completeness_web, target_execution_guard as guard, target_execution_journal as journal
from app.completeness_decisions import collection_authority
from app.database import make_engine
from app.main import create_app
from app.maintenance import MaintenanceBusy, ScratchMaintenance
from app.models import CatalogCollection
from app.tools.completeness_schema import migrate_authority_schema, migrate_decisions_schema
from test_scanner_reorganization import case, execute  # noqa: F401 - fixture
from test_v6_normal_operation import complete, settings_for


def rows(path, table):
    with sqlite3.connect(path) as db:
        return db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()


@pytest.fixture(params=["production", "gate"])
def normal(case, request):
    """A real E7 execution retired to NORMAL, then a fresh app.

    "production" mirrors create_app() under first_run.py (no engine gate; the
    process holds runtime.lock); "gate" is the shared maintenance=... harness.
    """
    owner, path, _ = case
    execute(case, resume_scanning=True)
    complete(path, owner.root)
    owner.close()
    engine = make_engine(f"sqlite:///{path}")
    try:
        assert migrate_decisions_schema(engine) is True
        assert migrate_authority_schema(engine) is True
    finally:
        engine.dispose()
    gate = ScratchMaintenance.existing(path, owner.root) if request.param == "gate" else None
    web = create_app(settings_for(path, owner.root), maintenance=gate)
    with TestClient(web) as client:  # Startup still runs the full V6 admission.
        response = client.get("/completeness", params={"page": 1})
        assert response.status_code == 200
        row, = response.context["rows"]
        yield path, owner.root, client, row, gate


def manual(client, row, reason="Ověřeno ručně", authority=None):
    return client.post(
        f"/completeness/titles/{row.title_id}/authority",
        data={"action": "manual", "authority": authority or row.authority_token, "reason": reason},
        follow_redirects=False,
    )


def forbid_history(monkeypatch):
    def history(*args, **kwargs):
        raise AssertionError("V6 guard/journal read by a Completeness decision")
    for target, name in ((guard, "_guard_state"), (guard, "_identity_history"),
                         (guard, "_require_no_evidence"), (guard, "ordinary_scan_admission"),
                         (journal, "load_journal")):
        monkeypatch.setattr(target, name, history)


def test_h2_decision_is_validated_idempotent_and_never_reads_v6_history(normal, monkeypatch):
    path, _, client, row, _ = normal
    forbid_history(monkeypatch)
    assert manual(client, row).status_code == 303
    saved, = rows(path, "completeness_authorities")
    current = client.get("/completeness", params={"page": 1}).context["rows"][0]
    assert current.status == "complete"
    assert manual(client, row).status_code == 303  # Identical repeat adds nothing.
    assert rows(path, "completeness_authorities") == [saved]
    assert manual(client, row, authority="stale-token").status_code == 409
    assert manual(client, current, reason=" ").status_code == 400
    returned = client.post(
        f"/completeness/titles/{row.title_id}/authority",
        data={"action": "automatic", "authority": current.authority_token},
        follow_redirects=False,
    )
    assert returned.status_code == 303
    history, = rows(path, "completeness_authorities")
    assert history[0] == saved[0] and history != saved  # Kept, only deactivated.


def test_d2_decision_is_validated_idempotent_and_never_reads_v6_history(normal, monkeypatch):
    path, _, client, row, _ = normal
    engine = make_engine(f"sqlite:///{path}")
    try:
        with Session(engine) as session:
            authority = collection_authority(session.get(CatalogCollection, row.collection_id))
    finally:
        engine.dispose()
    forbid_history(monkeypatch)
    url = f"/completeness/collections/{row.collection_id}/decision"
    data = {"state": "not_interested", "authority": authority}
    assert client.post(url, data={**data, "authority": "stale"}, follow_redirects=False).status_code == 409
    assert client.post(url, data={**data, "state": "bogus"}, follow_redirects=False).status_code == 400
    assert rows(path, "completeness_decisions") == []
    for _ in range(2):
        assert client.post(url, data=data, follow_redirects=False).status_code == 303
    assert len(rows(path, "completeness_decisions")) == 1
    response = client.get("/completeness", params={"page": 1})
    assert response.context["collection_decisions"][row.collection_id] == "not_interested"


def test_active_maintenance_rejects_h2_and_d2_without_writes(normal):
    path, root, client, row, gate = normal
    if gate is None:
        pytest.skip("production exclusion is runtime.lock, held by the app process itself")
    url = f"/completeness/collections/{row.collection_id}/decision"
    with ScratchMaintenance.existing(path, root).maintenance():
        assert manual(client, row).status_code == 503
        assert client.post(url, data={"state": "not_interested", "authority": "x"},
                           follow_redirects=False).status_code == 503
    assert rows(path, "completeness_authorities") == []
    assert rows(path, "completeness_decisions") == []
    assert manual(client, row).status_code == 303


def _busy():
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    return error


def test_database_error_rolls_back_and_lease_spans_the_transaction(normal, monkeypatch):
    path, root, client, row, gate = normal
    original = completeness_web.save_authority
    attempts = []

    def failing(session, **kwargs):
        original(session, **kwargs)
        session.flush()
        if gate is not None:
            with pytest.raises(MaintenanceBusy):
                with ScratchMaintenance.existing(path, root).maintenance():
                    pytest.fail("maintenance entered an admitted Completeness write")
        attempts.append(1)
        if len(attempts) == 1:
            raise OperationalError("COMMIT", {}, _busy())

    monkeypatch.setattr(completeness_web, "save_authority", failing)
    assert manual(client, row).status_code == 409
    assert rows(path, "completeness_authorities") == []
    assert manual(client, row).status_code == 303
    assert len(rows(path, "completeness_authorities")) == 1
