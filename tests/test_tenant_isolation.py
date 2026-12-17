"""Tenant isolation at the HTTP layer: a token for clinic B must
never read or write clinic A's data — not through the API, and not
through the store underneath it.

Needs a real Postgres server; skips otherwise (see test_pgstore.py).
"""

from __future__ import annotations

import pytest

from receptionist.app import create_app
from receptionist.config import ClinicConfig, Doctor, Settings
from receptionist.pgstore import PostgresStore
from tests.conftest import (
    next_working_day,
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
)

pytestmark = pytest.mark.skipif(
    not pg_server_available(),
    reason="no Postgres server at TEST_DATABASE_URL — "
           "start it with scripts/local_postgres.sh")

DB_NAME = "clinic_step1_tenant"


@pytest.fixture(scope="module")
def tenant_app():
    url = pg_fresh_db(DB_NAME)
    settings = Settings()
    settings.database.url = url
    app = create_app(settings)
    store: PostgresStore = app.state.store
    clinic_b = store.create_clinic(ClinicConfig(
        name="Second Clinic",
        doctors=[Doctor(name="Dr. Ananya Rao", specialty="General Physician"),
                 Doctor(name="Dr. Vikram Shah", specialty="Pediatrician")]))
    auth = app.state.auth_store
    auth.create_user("owner-a@test.clinic", "Secret123!", "owner",
                     store.clinic_id)
    auth.create_user("owner-b@test.clinic", "Secret123!", "owner",
                     clinic_b.id)
    from fastapi.testclient import TestClient

    from receptionist.auth import create_access_token

    client = TestClient(app, raise_server_exceptions=False)
    user_a = auth.get_by_email("owner-a@test.clinic")
    user_b = auth.get_by_email("owner-b@test.clinic")
    headers_a = {"Authorization": f"Bearer {create_access_token(user_a, app.state.jwt_secret)}"}
    headers_b = {"Authorization": f"Bearer {create_access_token(user_b, app.state.jwt_secret)}"}
    yield client, headers_a, headers_b, app, store, clinic_b.id
    store.close()
    pg_drop_db(DB_NAME)


def _book_body(slot, name="Riya Sharma"):
    return {"patient_name": name, "phone": "9876543210",
            "doctor": "Dr. Ananya Rao", "reason": "Fever",
            "start": slot.isoformat()}


def test_clinic_a_cannot_see_clinic_b_appointments(tenant_app):
    client, headers_a, headers_b, _app, _store, _clinic_b_id = tenant_app
    slot = next_working_day(days_ahead=2)
    assert client.post("/api/appointments", json=_book_body(slot),
                       headers=headers_a).status_code == 200
    # B lists: nothing (A's booking is invisible).
    assert client.get("/api/appointments", headers=headers_b).json() == []
    # B books its own; A lists: only A's.
    slot_b = next_working_day(days_ahead=3)
    assert client.post("/api/appointments",
                       json=_book_body(slot_b, name="B Patient"),
                       headers=headers_b).status_code == 200
    listed_a = client.get("/api/appointments", headers=headers_a).json()
    assert [a["patient_name"] for a in listed_a] == ["Riya Sharma"]
    listed_b = client.get("/api/appointments", headers=headers_b).json()
    assert [a["patient_name"] for a in listed_b] == ["B Patient"]


def test_call_logs_and_audit_are_scoped_per_clinic(tenant_app):
    client, headers_a, headers_b, _app, store, clinic_b_id = tenant_app
    # Book one appointment per clinic here, so this test stands alone.
    slot_a = next_working_day(days_ahead=4)
    slot_b = next_working_day(days_ahead=5)
    assert client.post("/api/appointments", json=_book_body(slot_a),
                       headers=headers_a).status_code == 200
    assert client.post("/api/appointments", json=_book_body(slot_b),
                       headers=headers_b).status_code == 200
    # Each audit trail shows only its own clinic's rows.
    audit_a = client.get("/api/audit", headers=headers_a).json()
    audit_b = client.get("/api/audit", headers=headers_b).json()
    assert audit_a and all(
        r["action"] == "booking_created" for r in audit_a)
    assert audit_b and all(
        r["action"] == "booking_created" for r in audit_b)
    assert {r["clinic_id"] for r in audit_a} == {store.clinic_id}
    assert {r["clinic_id"] for r in audit_b} == {clinic_b_id}
    # Call logs are scoped the same way: none exist yet for either.
    assert client.get("/api/calls", headers=headers_a).json() == []
    assert client.get("/api/calls", headers=headers_b).json() == []


def test_store_level_cross_clinic_read_returns_none(tenant_app):
    _client, _headers_a, _headers_b, _app, store, clinic_b_id = tenant_app
    from datetime import timedelta

    slot = next_working_day(days_ahead=6)
    a_appt = store.create_appointment(
        "Store Check", "9000000001", "Dr. Ananya Rao", "Checkup",
        slot, slot + timedelta(minutes=30))
    assert store.for_clinic(clinic_b_id).get_appointment(a_appt.id) is None
    assert store.for_clinic(
        store.clinic_id).get_appointment(a_appt.id) is not None
    assert store.for_clinic(clinic_b_id).find_by_phone("9000000001") == []


def test_login_writes_audit_row_on_postgres(tenant_app):
    client, headers_a, headers_b, _app, _store, _clinic_b_id = tenant_app
    response = client.post("/auth/login", json={
        "email": "owner-a@test.clinic", "password": "Secret123!"})
    assert response.status_code == 200
    audit_a = client.get("/api/audit", headers=headers_a).json()
    assert any(r["action"] == "login_success"
               and r["actor"] == "owner-a@test.clinic"
               for r in audit_a)
    # ...and clinic B's audit trail has no login_success for A.
    audit_b = client.get("/api/audit", headers=headers_b).json()
    assert not any(r["action"] == "login_success"
                   and r["actor"] == "owner-a@test.clinic"
                   for r in audit_b)


def test_users_list_is_scoped_per_clinic(tenant_app):
    client, headers_a, headers_b, _app, _store, _clinic_b_id = tenant_app
    users_a = client.get("/api/users", headers=headers_a).json()
    users_b = client.get("/api/users", headers=headers_b).json()
    assert [u["email"] for u in users_a] == ["owner-a@test.clinic"]
    assert [u["email"] for u in users_b] == ["owner-b@test.clinic"]
