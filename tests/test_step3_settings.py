"""Step 3 (DV-9): per-clinic DB config enforcement + settings API.

Clinic A is the seeded default (Dr. Ananya Rao / Dr. Vikram Shah,
09:00-19:00, Mon-Sat). Clinic B is deliberately different (only
Dr. Meera Nair, 10:00-14:00, Mon-Fri). Every test below must pass
with B enforced independently of A *and* of config.yaml (which
describes A): a booking that is legal for A must be rejected for B
when B's own config forbids it, and vice versa.

Also covered: GET/PATCH /api/clinic/settings (owner-only writes,
receptionist/doctor refused, bad patches rejected whole),
reschedule/cancel endpoints, MCP tools on the tenant config, the
mounted /mcp endpoint, and the SQLite fallback (read-only settings).

Needs a real Postgres server; skips otherwise.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest

from receptionist.app import create_app
from receptionist.auth import create_access_token
from receptionist.config import ClinicConfig, Doctor, Settings
from receptionist.mcp_server import ClinicTools
from receptionist.sms import StubSmsSender
from receptionist.timeutil import now_in
from tests.conftest import (
    KOLKATA,
    next_working_day,
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
)

pytestmark = pytest.mark.skipif(
    not pg_server_available(),
    reason="no Postgres server at TEST_DATABASE_URL — "
           "start it with scripts/local_postgres.sh")

DB_NAME = "clinic_step3_settings"

CLINIC_B = ClinicConfig(
    name="Second Clinic",
    phone="+91 91111 11111",
    address="2 Second Road",
    hours="Monday to Friday, 10:00 AM to 2:00 PM. Closed on weekends.",
    consultation_fee="Rs. 700 for a general consultation",
    doctors=[Doctor(name="Dr. Meera Nair", specialty="Dermatologist")],
    services=["Skin consultation"],
    slot_minutes=30,
    work_start="10:00",
    work_end="14:00",
    working_days=[0, 1, 2, 3, 4],
    timezone="Asia/Kolkata",
)


@pytest.fixture(scope="module")
def step3_app():
    url = pg_fresh_db(DB_NAME)
    settings = Settings()
    settings.database.url = url
    app = create_app(settings)
    store = app.state.store
    clinic_b = store.create_clinic(CLINIC_B)
    auth = app.state.auth_store
    auth.create_user("owner-a@test.clinic", "Secret123!", "owner",
                     store.clinic_id)
    auth.create_user("owner-b@test.clinic", "Secret123!", "owner",
                     clinic_b.id)
    auth.create_user("recept-b@test.clinic", "Secret123!", "receptionist",
                     clinic_b.id)
    auth.create_user("doctor-b@test.clinic", "Secret123!", "doctor",
                     clinic_b.id)
    from fastapi.testclient import TestClient

    # The client runs as a context manager so the app lifespan runs:
    # that is what starts the mounted MCP session manager (DV-27).
    with TestClient(app, raise_server_exceptions=False) as client:
        def headers(email):
            user = auth.get_by_email(email)
            return {"Authorization":
                    f"Bearer {create_access_token(user, app.state.jwt_secret)}"}

        yield client, headers, app, store, clinic_b.id
    store.close()
    pg_drop_db(DB_NAME)


def _next_mon_fri(days_ahead: int = 1) -> object:
    """A future Mon-Fri date at 10:30, aware in Asia/Kolkata."""
    day = now_in(KOLKATA) + timedelta(days=days_ahead)
    while day.weekday() >= 5:  # Saturday/Sunday — B is closed
        day += timedelta(days=1)
    return day.replace(hour=10, minute=30, second=0, microsecond=0)


def _next_saturday(days_ahead: int = 1) -> object:
    day = now_in(KOLKATA) + timedelta(days=days_ahead)
    while day.weekday() != 5:
        day += timedelta(days=1)
    return day.replace(hour=10, minute=30, second=0, microsecond=0)


def _body(slot, doctor="Dr. Ananya Rao", name="Riya Sharma"):
    return {"patient_name": name, "phone": "9876543210",
            "doctor": doctor, "reason": "Fever",
            "start": slot.isoformat()}


# -- settings read ---------------------------------------------------------

def test_settings_get_returns_each_clinics_own_config(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    settings_a = client.get("/api/clinic/settings",
                            headers=headers("owner-a@test.clinic")).json()
    assert settings_a["name"] == "Sunrise Family Clinic"
    assert [d["name"] for d in settings_a["doctors"]] == [
        "Dr. Ananya Rao", "Dr. Vikram Shah"]
    assert settings_a["work_start"] == "09:00"
    assert settings_a["work_end"] == "19:00"
    assert settings_a["subscription_active"] is False
    assert settings_a["subscription_status"] == "not_configured"
    settings_b = client.get("/api/clinic/settings",
                            headers=headers("owner-b@test.clinic")).json()
    assert settings_b["name"] == "Second Clinic"
    assert [d["name"] for d in settings_b["doctors"]] == ["Dr. Meera Nair"]
    assert settings_b["work_start"] == "10:00"
    assert settings_b["work_end"] == "14:00"
    assert settings_b["working_days"] == [0, 1, 2, 3, 4]
    assert settings_b["consultation_fee"].startswith("Rs. 700")


def test_settings_get_allowed_for_receptionist(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    response = client.get("/api/clinic/settings",
                          headers=headers("recept-b@test.clinic"))
    assert response.status_code == 200
    assert response.json()["name"] == "Second Clinic"


def test_settings_get_needs_auth(step3_app):
    client, _headers, _app, _store, _clinic_b_id = step3_app
    assert client.get("/api/clinic/settings").status_code == 401


# -- settings write ---------------------------------------------------------

def test_settings_patch_owner_only_and_scoped(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    # Receptionist and doctor may not write.
    for email in ("recept-b@test.clinic", "doctor-b@test.clinic"):
        response = client.patch(
            "/api/clinic/settings", json={"work_end": "15:00"},
            headers=headers(email))
        assert response.status_code == 403
    # Owner of B changes B's hours; A is untouched.
    response = client.patch(
        "/api/clinic/settings",
        json={"work_end": "15:00", "services": ["Skin consultation",
                                                "Hair consultation"]},
        headers=headers("owner-b@test.clinic"))
    assert response.status_code == 200
    assert response.json()["work_end"] == "15:00"
    assert "Hair consultation" in response.json()["services"]
    settings_a = client.get("/api/clinic/settings",
                            headers=headers("owner-a@test.clinic")).json()
    assert settings_a["work_end"] == "19:00"
    assert settings_a["services"] != ["Skin consultation",
                                      "Hair consultation"]
    # The change is enforced, not just stored: B can now book 14:30.
    slot = _next_mon_fri(days_ahead=2).replace(hour=14, minute=30)
    booked = client.post(
        "/api/appointments",
        json=_body(slot, doctor="Dr. Meera Nair", name="B Late"),
        headers=headers("owner-b@test.clinic"))
    assert booked.status_code == 200
    # Restore B's hours so later tests see the documented 10:00-14:00.
    response = client.patch(
        "/api/clinic/settings", json={"work_end": "14:00"},
        headers=headers("owner-b@test.clinic"))
    assert response.status_code == 200


def test_settings_patch_rejects_bad_config_whole(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    before = client.get("/api/clinic/settings",
                        headers=headers("owner-b@test.clinic")).json()
    # End before start.
    assert client.patch(
        "/api/clinic/settings", json={"work_end": "09:00"},
        headers=headers("owner-b@test.clinic")).status_code == 422
    # Unknown timezone.
    assert client.patch(
        "/api/clinic/settings", json={"timezone": "Mars/Olympus"},
        headers=headers("owner-b@test.clinic")).status_code == 422
    # No doctors left.
    assert client.patch(
        "/api/clinic/settings", json={"doctors": []},
        headers=headers("owner-b@test.clinic")).status_code == 422
    # Nothing to update.
    assert client.patch(
        "/api/clinic/settings", json={},
        headers=headers("owner-b@test.clinic")).status_code == 422
    # Nothing changed by the rejected patches.
    after = client.get("/api/clinic/settings",
                       headers=headers("owner-b@test.clinic")).json()
    assert after == before


def test_settings_patch_writes_audit_row(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    client.patch("/api/clinic/settings", json={"phone": "+91 92222 22222"},
                 headers=headers("owner-b@test.clinic"))
    audit = client.get("/api/audit",
                       headers=headers("owner-b@test.clinic")).json()
    assert any(r["action"] == "clinic_settings_updated"
               and r["actor"] == "owner-b@test.clinic" for r in audit)


# -- booking enforcement per tenant -----------------------------------------

def test_booking_enforced_against_each_clinics_own_doctors(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    slot = _next_mon_fri(days_ahead=3)
    # B's doctor books fine for B …
    assert client.post(
        "/api/appointments",
        json=_body(slot, doctor="Dr. Meera Nair", name="B Patient"),
        headers=headers("owner-b@test.clinic")).status_code == 200
    # … but is unknown to A (config.yaml / A both lack her) …
    assert client.post(
        "/api/appointments",
        json=_body(slot, doctor="Dr. Meera Nair", name="A Patient"),
        headers=headers("owner-a@test.clinic")).status_code == 422
    # … and A's doctor is unknown to B.
    assert client.post(
        "/api/appointments",
        json=_body(slot, doctor="Dr. Ananya Rao", name="B Patient 2"),
        headers=headers("owner-b@test.clinic")).status_code == 422


def test_booking_enforced_against_each_clinics_own_hours(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    # 09:30 is inside A's hours (09:00-19:00) but before B opens (10:00).
    early = _next_mon_fri(days_ahead=4).replace(hour=9, minute=30)
    assert client.post(
        "/api/appointments",
        json=_body(early, name="A Early"),
        headers=headers("owner-a@test.clinic")).status_code == 200
    assert client.post(
        "/api/appointments",
        json=_body(early, doctor="Dr. Meera Nair", name="B Early"),
        headers=headers("owner-b@test.clinic")).status_code == 422
    # 14:30 is after B closes (14:00) but inside A's hours.
    late = _next_mon_fri(days_ahead=5).replace(hour=14, minute=30)
    assert client.post(
        "/api/appointments",
        json=_body(late, doctor="Dr. Meera Nair", name="B Late 2"),
        headers=headers("owner-b@test.clinic")).status_code == 422
    assert client.post(
        "/api/appointments",
        json=_body(late, name="A Late"),
        headers=headers("owner-a@test.clinic")).status_code == 200


def test_booking_enforced_against_each_clinics_own_working_days(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    saturday = _next_saturday(days_ahead=1)
    # Saturday: A is open (Mon-Sat), B is closed (Mon-Fri).
    assert client.post(
        "/api/appointments",
        json=_body(saturday, name="A Saturday"),
        headers=headers("owner-a@test.clinic")).status_code == 200
    response = client.post(
        "/api/appointments",
        json=_body(saturday, doctor="Dr. Meera Nair", name="B Saturday"),
        headers=headers("owner-b@test.clinic"))
    assert response.status_code == 422
    assert "closed" in response.text.lower()


# -- reschedule / cancel endpoints -------------------------------------------

def test_reschedule_and_cancel_endpoints(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    slot = next_working_day(days_ahead=6)
    booked = client.post("/api/appointments", json=_body(slot),
                         headers=headers("owner-a@test.clinic")).json()
    appt_id = booked["id"]
    # Move to a valid slot.
    new_slot = next_working_day(days_ahead=7).replace(hour=11, minute=0)
    moved = client.patch(f"/api/appointments/{appt_id}",
                         json={"start": new_slot.isoformat()},
                         headers=headers("owner-a@test.clinic"))
    assert moved.status_code == 200
    assert moved.json()["start"].startswith(
        new_slot.strftime("%Y-%m-%dT11:00"))
    # Move to a closed day: rejected, booking unchanged.
    from tests.conftest import next_sunday

    sunday = next_sunday(days_ahead=1)
    assert client.patch(
        f"/api/appointments/{appt_id}",
        json={"start": sunday.isoformat()},
        headers=headers("owner-a@test.clinic")).status_code == 422
    # Unknown id: 404.
    assert client.patch("/api/appointments/999999",
                        json={"start": new_slot.isoformat()},
                        headers=headers("owner-a@test.clinic")).status_code == 404
    assert client.delete("/api/appointments/999999",
                         headers=headers("owner-a@test.clinic")).status_code == 404
    # Cancel, then rescheduling the cancelled booking is 404 and a
    # second cancel is 404 too.
    cancelled = client.delete(f"/api/appointments/{appt_id}",
                              headers=headers("owner-a@test.clinic"))
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert client.patch(
        f"/api/appointments/{appt_id}",
        json={"start": new_slot.isoformat()},
        headers=headers("owner-a@test.clinic")).status_code == 404
    assert client.delete(f"/api/appointments/{appt_id}",
                         headers=headers("owner-a@test.clinic")).status_code == 404


def test_reschedule_conflict_is_409(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    slot_a = next_working_day(days_ahead=8).replace(hour=10, minute=30)
    slot_b = next_working_day(days_ahead=8).replace(hour=11, minute=0)
    first = client.post("/api/appointments", json=_body(slot_a),
                        headers=headers("owner-a@test.clinic")).json()
    second = client.post("/api/appointments", json=_body(slot_b),
                         headers=headers("owner-a@test.clinic")).json()
    assert client.patch(
        f"/api/appointments/{second['id']}",
        json={"start": slot_a.isoformat()},
        headers=headers("owner-a@test.clinic")).status_code == 409
    assert client.delete(f"/api/appointments/{first['id']}",
                         headers=headers("owner-a@test.clinic")).status_code == 200
    assert client.delete(f"/api/appointments/{second['id']}",
                         headers=headers("owner-a@test.clinic")).status_code == 200


# -- MCP tools use the tenant config too --------------------------------------

def test_mcp_tools_use_tenant_config(step3_app):
    _client, headers, app, store, _clinic_b_id = step3_app
    tools = ClinicTools(app.state.settings, store, app.state.auth_store,
                        app.state.jwt_secret, sms_sender=StubSmsSender())
    token_b = headers("owner-b@test.clinic")["Authorization"][7:]
    user_b = tools.authenticate(token_b)
    info = asyncio.run(tools.get_clinic_info(user_b))
    assert info["name"] == "Second Clinic"
    assert [d["name"] for d in info["doctors"]] == ["Dr. Meera Nair"]
    slot = _next_mon_fri(days_ahead=9).isoformat()
    booked = asyncio.run(tools.book_appointment(
        user_b, "MCP Patient", "9876543210", "Dr. Meera Nair", "Skin",
        slot))
    assert booked["status"] == "booked"
    with pytest.raises(ValueError, match="unknown doctor"):
        asyncio.run(tools.book_appointment(
            user_b, "MCP Patient", "9876543210", "Dr. Ananya Rao",
            "Fever", _next_mon_fri(days_ahead=10).isoformat()))


# -- mounted MCP endpoint ------------------------------------------------------

def _sse_payloads(text: str) -> list[dict]:
    payloads = []
    for line in text.splitlines():
        if line.startswith("data:"):
            payloads.append(json.loads(line[5:].strip()))
    return payloads


def test_mounted_mcp_initialize_and_list_tools(step3_app):
    client, headers, _app, _store, _clinic_b_id = step3_app
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-03-26",
                         "capabilities": {},
                         "clientInfo": {"name": "step3-test",
                                        "version": "0.1"}}},
        headers={"Accept": "application/json, text/event-stream"})
    assert response.status_code == 200
    payloads = _sse_payloads(response.text)
    assert payloads, "no JSON-RPC payload in the /mcp SSE response"
    assert "protocolVersion" in payloads[0]["result"]
    session_id = response.headers.get("mcp-session-id")
    assert session_id, "mounted /mcp did not return a session id"
    session_headers = {"Accept": "application/json, text/event-stream",
                       "mcp-session-id": session_id}
    listed = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list",
              "params": {}},
        headers=session_headers)
    assert listed.status_code == 200
    tool_names = [t["name"] for t in
                  _sse_payloads(listed.text)[0]["result"]["tools"]]
    assert "book_appointment" in tool_names
    assert "get_clinic_info" in tool_names
    # A tool call through the mount, authenticated as clinic B.
    token = headers("owner-b@test.clinic")["Authorization"]
    called = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "get_clinic_info", "arguments": {}}},
        headers={**session_headers, "Authorization": token})
    assert called.status_code == 200
    result = _sse_payloads(called.text)[0]["result"]
    assert "Second Clinic" in json.dumps(result)


# -- SQLite fallback ------------------------------------------------------------

def test_settings_sqlite_read_only(tmp_path):
    from tests.conftest import authed_client

    settings = Settings()
    settings.database.path = str(tmp_path / "settings.db")
    client, _, _ = authed_client(settings)
    response = client.get("/api/clinic/settings")
    assert response.status_code == 200
    assert response.json()["name"] == settings.clinic.name
    assert response.json()["subscription_status"] == "not_configured"
    assert client.patch("/api/clinic/settings",
                        json={"work_end": "15:00"}).status_code == 404
