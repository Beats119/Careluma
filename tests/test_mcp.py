"""Step 2: MCP server tests — tools via ClinicTools directly, plus
the in-memory MCP client (7 tools, ctx excluded from schemas,
unauthenticated calls rejected). Cross-tenant + audit tests run on
Postgres and skip cleanly when no server is available."""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp import Client

from receptionist.app import create_app
from receptionist.auth import AuthStore, create_access_token
from receptionist.config import ClinicConfig, Doctor, Settings
from receptionist.mcp_server import (
    ClinicTools,
    McpAuthError,
    create_mcp_server,
)
from receptionist.sms import StubSmsSender
from tests.conftest import next_working_day

SECRET = "test-mcp-jwt-secret"


def _tools_for_sqlite(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "mcp.db")
    app = create_app(settings)
    tools = ClinicTools(settings, app.state.store, app.state.auth_store,
                        app.state.jwt_secret, sms_sender=StubSmsSender())
    return settings, app, tools


def _user(tools, email="owner@test.clinic", clinic_id=1):
    user_row = tools.auth_store.create_user(email, "TestPass123!",
                                            "owner", clinic_id)
    token = create_access_token(user_row, tools.jwt_secret)
    return tools.authenticate(token)


def _slot_iso(days_ahead=1):
    day = next_working_day(days_ahead)
    return day.replace(hour=10, minute=30).isoformat()


def _book(tools, user, start=None, name="Riya Sharma"):
    return asyncio.run(tools.book_appointment(
        user, name, "9876543210", "Dr. Ananya Rao", "Fever",
        start or _slot_iso()))


# -- happy path (SQLite) ------------------------------------------------------

def test_mcp_book_reschedule_cancel_list(tmp_path):
    _, _, tools = _tools_for_sqlite(tmp_path)
    user = _user(tools)
    slots = asyncio.run(tools.list_free_slots(
        user, "Dr. Ananya Rao", next_working_day(1).date().isoformat()))
    assert slots["doctor"] == "Dr. Ananya Rao"
    assert len(slots["slots"]) >= 1

    booked = _book(tools, user)
    assert booked["patient_name"] == "Riya Sharma"
    assert booked["status"] == "booked"

    listed = asyncio.run(tools.list_appointments(user))
    assert len(listed["appointments"]) == 1

    moved = asyncio.run(tools.reschedule_appointment(
        user, booked["id"], _slot_iso(days_ahead=2)))
    assert moved["status"] == "booked"

    cancelled = asyncio.run(tools.cancel_appointment(user, booked["id"]))
    assert cancelled["status"] == "cancelled"
    # Unfiltered list still shows the cancelled booking; the booked
    # list is empty and the cancelled list has it.
    assert asyncio.run(tools.list_appointments(
        user, status="booked"))["appointments"] == []
    assert len(asyncio.run(tools.list_appointments(
        user, status="cancelled"))["appointments"]) == 1


def test_mcp_send_reminder_marks_sent(tmp_path):
    _, _, tools = _tools_for_sqlite(tmp_path)
    user = _user(tools)
    booked = _book(tools, user)
    result = asyncio.run(tools.send_reminder(user, booked["id"]))
    assert result == {"appointment_id": booked["id"], "sent": True,
                      "phone": "******3210"}
    assert len(tools.sms_sender.sent) == 1
    assert tools.sms_sender.sent[0]["phone"] == "9876543210"
    # Second reminder is a fresh send (the tool is "send now"); the
    # appointment is marked sent so the hourly job will not repeat it.
    appt = tools.store.get_appointment(booked["id"])
    assert appt.reminder_sent is True


def test_mcp_get_clinic_info(tmp_path):
    settings, _, tools = _tools_for_sqlite(tmp_path)
    user = _user(tools)
    info = asyncio.run(tools.get_clinic_info(user))
    assert info["name"] == settings.clinic.name
    assert info["clinic_id"] == 1
    assert any(d["name"] == "Dr. Ananya Rao" for d in info["doctors"])


def test_mcp_book_validates_doctor_and_time(tmp_path):
    _, _, tools = _tools_for_sqlite(tmp_path)
    user = _user(tools)
    # Booking via the tool goes through booking_service validation:
    # an unknown doctor is refused, not booked.
    with pytest.raises(ValueError, match="unknown doctor"):
        asyncio.run(tools.book_appointment(
            user, "Riya Sharma", "9876543210", "Dr. No Such Name",
            "Fever", _slot_iso()))
    # A time in the past is refused too.
    with pytest.raises(ValueError):
        asyncio.run(tools.book_appointment(
            user, "Riya Sharma", "9876543210", "Dr. Ananya Rao",
            "Fever", "2020-01-06T10:30:00"))


# -- auth ----------------------------------------------------------------------

def test_mcp_authenticate_missing_bad_and_deactivated(tmp_path):
    _, _, tools = _tools_for_sqlite(tmp_path)
    with pytest.raises(McpAuthError, match="unauthenticated"):
        tools.authenticate(None)
    with pytest.raises(McpAuthError, match="unauthenticated"):
        tools.authenticate("Bearer not-a-token")
    user_row = tools.auth_store.create_user(
        "gone@test.clinic", "TestPass123!", "owner", 1)
    token = create_access_token(user_row, tools.jwt_secret)
    tools.auth_store.set_active(user_row.id, False)
    with pytest.raises(McpAuthError, match="deactivated"):
        tools.authenticate(token)


def test_mcp_scoped_store_refuses_other_clinic_on_sqlite(tmp_path):
    from receptionist.auth import TokenUser

    _, _, tools = _tools_for_sqlite(tmp_path)
    user = TokenUser(id=1, email="x@test.clinic", role="owner", clinic_id=2)
    with pytest.raises(McpAuthError, match="not served"):
        tools.scoped_store(user)


# -- in-memory MCP client ---------------------------------------------------------

def test_mcp_client_authenticated_stdio_token_calls_tools(tmp_path):
    """Stdio mode: the operator's service token is validated once at
    startup and every tool call runs as that user — this exercises
    the MCP wrapper functions (not just ClinicTools)."""
    _, _, tools = _tools_for_sqlite(tmp_path)
    user_row = tools.auth_store.create_user(
        "mcp@test.clinic", "TestPass123!", "owner", 1)
    token = create_access_token(user_row, tools.jwt_secret)
    server = create_mcp_server(tools.settings, tools.store,
                               tools.auth_store, tools.jwt_secret,
                               service_token=token)
    client = Client(server)

    async def _run():
        async with client:
            info = await client.call_tool("get_clinic_info", {})
            assert info.is_error is False
            data = json.loads(info.content[0].text)
            assert data["name"] == "Sunrise Family Clinic"
            slots = await client.call_tool("list_free_slots", {
                "doctor": "Dr. Ananya Rao",
                "day": next_working_day(1).date().isoformat()})
            assert slots.is_error is False
            booked = await client.call_tool("book_appointment", {
                "patient_name": "Riya Sharma", "phone": "9876543210",
                "doctor": "Dr. Ananya Rao", "reason": "Fever",
                "start": _slot_iso()})
            assert booked.is_error is False
            data = json.loads(booked.content[0].text)
            assert data["patient_name"] == "Riya Sharma"
            cancelled = await client.call_tool("cancel_appointment", {
                "appointment_id": data["id"]})
            assert cancelled.is_error is False

    asyncio.run(_run())


def test_mcp_main_rejects_token_with_http(monkeypatch, tmp_path):
    """--token is stdio-only: main() refuses it with --http before
    starting any server (the check lives in main, after the store
    is built, so this runs it with an isolated throwaway DB)."""
    from receptionist import mcp_server

    monkeypatch.setenv("CLINIC_DB_PATH", str(tmp_path / "main.db"))
    monkeypatch.setattr("sys.argv", ["mcp_server", "--http",
                                     "--token", "some-token"])
    with pytest.raises(ValueError, match="stdio mode only"):
        mcp_server.main()
    _, _, tools = _tools_for_sqlite(tmp_path)
    server = create_mcp_server(tools.settings, tools.store,
                               tools.auth_store, tools.jwt_secret)
    client = Client(server)

    async def _run():
        async with client:
            listed = await client.list_tools()
            names = [t.name for t in listed.tools]
            assert names == ["list_free_slots", "book_appointment",
                             "reschedule_appointment", "cancel_appointment",
                             "list_appointments", "send_reminder",
                             "get_clinic_info"]
            for tool in listed.tools:
                # ctx is an implementation detail, never a tool param.
                assert "ctx" not in tool.input_schema.get("properties", {})
            result = await client.call_tool(
                "get_clinic_info", {})
            assert result.is_error is True
            return names

    names = asyncio.run(_run())
    assert len(names) == 7


# -- Postgres: cross-tenant refusal + audit ---------------------------------------

def _pg_tools(db_name):
    from receptionist.pgstore import PostgresStore
    from tests.conftest import pg_fresh_db, pg_server_available

    if not pg_server_available():
        pytest.skip("no Postgres server at TEST_DATABASE_URL")
    url = pg_fresh_db(db_name)
    settings = Settings()
    store = PostgresStore(url)
    store.ensure_schema()
    store.seed_default_clinic(settings)
    auth_store = AuthStore(store.engine)
    auth_store.ensure_schema()
    tools = ClinicTools(settings, store, auth_store, SECRET,
                        sms_sender=StubSmsSender())
    return settings, store, auth_store, tools


def test_mcp_cross_tenant_refusal_pg():

    _, store, _, tools = _pg_tools("test_step2_mcp_x")
    try:
        other = ClinicConfig(
            name="Second Clinic", phone="+91 91111 11111",
            doctors=[Doctor(name="Dr. Vikram Shah",
                            specialty="Pediatrician")])
        clinic_b = store.create_clinic(other)
        user_a = _user(tools, "a@test.clinic", clinic_id=1)
        user_b = _user(tools, "b@test.clinic", clinic_id=clinic_b.id)
        booked = _book(tools, user_a)
        # Clinic B cannot see clinic A's appointment at all.
        assert asyncio.run(tools.list_appointments(user_b))[
            "appointments"] == []
        with pytest.raises(ValueError, match="No active appointment"):
            asyncio.run(tools.cancel_appointment(user_b, booked["id"]))
        # And clinic A can still cancel its own.
        assert asyncio.run(tools.cancel_appointment(
            user_a, booked["id"]))["status"] == "cancelled"
    finally:
        from tests.conftest import pg_drop_db

        store.close()
        pg_drop_db("test_step2_mcp_x")


def test_mcp_audit_rows_written_pg():
    _, store, _, tools = _pg_tools("test_step2_mcp_audit")
    try:
        user = _user(tools, "audit@test.clinic", clinic_id=1)
        booked = _book(tools, user)
        asyncio.run(tools.send_reminder(user, booked["id"]))
        rows = store.list_audit(clinic_id=1)
        actions = {(r["action"], r["actor"]) for r in rows}
        assert ("booking_created", "mcp:audit@test.clinic") in actions
        assert ("reminder_sent", "mcp:audit@test.clinic") in actions
    finally:
        from tests.conftest import pg_drop_db

        store.close()
        pg_drop_db("test_step2_mcp_audit")
