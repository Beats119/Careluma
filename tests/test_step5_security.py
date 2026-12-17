"""Step 5: security — headers, CORS, auth bypass, injection-shaped
inputs, XSS escaping, webhook re-verification, JWT review, RLS
re-verification."""

from __future__ import annotations

from datetime import timedelta

import pytest

from receptionist.auth import create_access_token, create_token
from receptionist.config import Settings
from tests.conftest import (
    authed_client,
    next_working_day,
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
)

EXPECTED_HEADERS = {
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "content-security-policy": (
        "default-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'"),
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}


def _client(tmp_path, **overrides):
    settings = Settings()
    settings.database.path = str(tmp_path / "sec.db")
    for key, value in overrides.items():
        setattr(settings, key, value)
    client, headers, app = authed_client(settings)
    return client, headers, app, settings


def _booking_body(slot, **overrides):
    body = {"patient_name": "Riya Sharma", "phone": "9876543210",
            "doctor": "Dr. Ananya Rao", "reason": "Fever",
            "start": slot.isoformat()}
    body.update(overrides)
    return body


# -- security headers ------------------------------------------------------

@pytest.mark.parametrize("path", ["/health", "/api/appointments", "/"])
def test_security_headers_present(tmp_path, path):
    client, headers, _app, _settings = _client(tmp_path)
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    for header, value in EXPECTED_HEADERS.items():
        assert response.headers.get(header) == value, header


def test_security_headers_on_error_responses(tmp_path):
    client, _headers, _app, _settings = _client(tmp_path)
    client.headers.clear()  # drop the default Bearer token
    response = client.get("/api/appointments")  # no token -> 401
    assert response.status_code == 401
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"


# -- CORS --------------------------------------------------------------------

def test_cors_rejects_unknown_origin(tmp_path):
    client, _headers, _app, _settings = _client(tmp_path)
    response = client.options(
        "/api/appointments",
        headers={"Origin": "https://evil.example",
                 "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in response.headers


def test_cors_allows_configured_dev_origin(tmp_path):
    client, _headers, _app, _settings = _client(tmp_path)
    response = client.options(
        "/api/appointments",
        headers={"Origin": "http://localhost:3000",
                 "Access-Control-Request-Method": "POST"})
    assert (response.headers.get("access-control-allow-origin")
            == "http://localhost:3000")


def test_cors_empty_allowlist_allows_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "")
    settings = Settings.load()
    assert settings.security.cors_origins == []
    settings.database.path = str(tmp_path / "cors.db")
    client, _headers, _app = authed_client(settings)
    response = client.options(
        "/api/appointments",
        headers={"Origin": "http://localhost:3000",
                 "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in response.headers


# -- auth bypass ---------------------------------------------------------------

PROTECTED_GETS = ["/", "/api/appointments", "/api/calls", "/api/audit",
                  "/api/users", "/api/billing", "/api/clinic/settings",
                  "/auth/me"]


@pytest.mark.parametrize("path", PROTECTED_GETS)
def test_no_token_rejected_on_every_protected_route(tmp_path, path):
    client, _headers, _app, _settings = _client(tmp_path)
    client.headers.clear()
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", PROTECTED_GETS)
def test_expired_token_rejected_on_every_protected_route(tmp_path, path):
    client, _headers, app, _settings = _client(tmp_path)
    user = app.state.auth_store.get_by_email("owner@test.clinic")
    expired = create_token(
        {"sub": str(user.id), "email": user.email, "role": user.role,
         "clinic_id": user.clinic_id},
        app.state.jwt_secret, timedelta(seconds=-1), "access")
    response = client.get(path, headers={
        "Authorization": f"Bearer {expired}"})
    assert response.status_code == 401


def test_tampered_token_rejected(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    token = headers["Authorization"].split(" ", 1)[1]
    tampered = token[:-2] + ("aa" if token[-2:] != "aa" else "bb")
    assert client.get(
        "/api/appointments",
        headers={"Authorization": f"Bearer {tampered}"}).status_code == 401


def test_refresh_token_cannot_pose_as_access_token(tmp_path):
    from receptionist.auth import create_refresh_token

    client, _headers, app, _settings = _client(tmp_path)
    user = app.state.auth_store.get_by_email("owner@test.clinic")
    refresh = create_refresh_token(user, app.state.jwt_secret)
    assert client.get(
        "/api/appointments",
        headers={"Authorization": f"Bearer {refresh}"}).status_code == 401


def test_token_from_another_secret_rejected(tmp_path):
    client, _headers, app, _settings = _client(tmp_path)
    user = app.state.auth_store.get_by_email("owner@test.clinic")
    foreign = create_access_token(user, "a-completely-different-secret")
    assert client.get(
        "/api/appointments",
        headers={"Authorization": f"Bearer {foreign}"}).status_code == 401


def test_wrong_clinic_token_cannot_read_or_write(tmp_path):
    from receptionist.config import Settings as _Settings

    settings = _Settings()
    settings.database.path = str(tmp_path / "clinic2.db")
    client, _headers, _app = authed_client(
        settings, role="owner", email="owner2@test.clinic", clinic_id=2)
    # SQLite fallback serves one clinic: a clinic-2 user is refused
    # rather than silently served clinic 1's data.
    assert client.get("/api/appointments").status_code == 403
    slot = next_working_day()
    assert client.post("/api/appointments",
                       json=_booking_body(slot)).status_code == 403


def test_receptionist_cannot_read_audit_or_billing(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "roles.db")
    client, _headers, _app = authed_client(
        settings, role="receptionist", email="rec@test.clinic")
    assert client.get("/api/audit").status_code == 403
    assert client.get("/api/billing").status_code == 403
    assert client.get("/api/users").status_code == 403
    # ...but can read and write bookings (their job).
    assert client.get("/api/appointments").status_code == 200


# -- injection-shaped inputs ---------------------------------------------------

def test_sql_injection_shaped_doctor_rejected_and_tables_intact(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    slot = next_working_day()
    response = client.post("/api/appointments", json=_booking_body(
        slot, doctor="Dr. Ananya Rao'; DROP TABLE appointments; --"),
        headers=headers)
    assert response.status_code == 422
    # The table is intact and still listable.
    assert client.get("/api/appointments", headers=headers).status_code == 200
    assert client.post("/api/appointments", json=_booking_body(slot),
                       headers=headers).status_code == 200


def test_sql_injection_shaped_name_stored_literally(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    slot = next_working_day()
    evil = "' OR '1'='1"
    response = client.post("/api/appointments",
                           json=_booking_body(slot, patient_name=evil),
                           headers=headers)
    assert response.status_code == 200
    rows = client.get("/api/appointments", headers=headers).json()
    assert len(rows) == 1  # no row multiplication, no dump
    assert rows[0]["patient_name"] == evil


def test_sql_injection_shaped_query_param_is_inert(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    response = client.get(
        "/api/appointments",
        params={"doctor": "' OR 1=1 --"}, headers=headers)
    assert response.status_code == 200
    assert response.json() == []


# -- XSS-shaped strings ---------------------------------------------------------

def test_xss_shaped_name_escaped_in_dashboard(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    slot = next_working_day()
    payload = "<script>alert(1)</script>"
    response = client.post("/api/appointments",
                           json=_booking_body(slot, patient_name=payload),
                           headers=headers)
    assert response.status_code == 200
    page = client.get("/", headers=headers)
    assert page.status_code == 200
    assert "<script>alert(1)</script>" not in page.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text


def test_xss_shaped_reason_escaped_in_dashboard(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    slot = next_working_day()
    payload = "<img src=x onerror=alert(1)>"
    assert client.post(
        "/api/appointments",
        json=_booking_body(slot, reason=payload),
        headers=headers).status_code == 200
    page = client.get("/", headers=headers)
    assert "<img src=x onerror=alert(1)>" not in page.text
    assert "&lt;img" in page.text


def test_api_returns_json_not_html_for_xss_strings(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    slot = next_working_day()
    payload = "<script>alert(1)</script>"
    client.post("/api/appointments",
                json=_booking_body(slot, patient_name=payload),
                headers=headers)
    response = client.get("/api/appointments", headers=headers)
    assert "application/json" in response.headers["content-type"]
    assert response.json()[0]["patient_name"] == payload


# -- webhook signature re-verification -------------------------------------------

def test_plivo_forged_signature_rejected_when_token_set(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "plivo-sec.db")
    settings.plivo.auth_token = "plivo-secret-token"
    client, _headers, _app = authed_client(settings)
    response = client.post("/plivo/answer", data={
        "CallUUID": "uuid-1", "From": "9876543210", "To": "919876543210"})
    assert response.status_code == 403


def test_razorpay_forged_signature_rejected(tmp_path):
    import hashlib
    import hmac as _hmac
    import json as _json

    settings = Settings()
    settings.database.path = str(tmp_path / "rzp-sec.db")
    settings.billing.key_id = "rzp_test_123"
    settings.billing.webhook_secret = "whsec-test"
    client, _headers, _app = authed_client(settings)
    body = _json.dumps({"event": "subscription.activated"}).encode()
    bad_sig = _hmac.new(b"wrong-secret", body,
                        hashlib.sha256).hexdigest()
    response = client.post("/razorpay/webhook", content=body,
                           headers={"X-Razorpay-Signature": bad_sig})
    assert response.status_code == 401


# -- RLS re-verification (Postgres) ------------------------------------------------

@pytest.mark.skipif(not pg_server_available(),
                    reason="needs local Postgres (scripts/local_postgres.sh)")
def test_cross_tenant_reads_and_writes_fail():
    """Clinic A's token must never see clinic B's bookings, and a
    direct cross-tenant write through clinic A's scoped store must
    not land in clinic B. (The restricted-role RLS proof lives in
    tests/test_tenant_isolation.py; this re-verifies the app layer
    on the Step 5 tree.)"""
    from receptionist.config import ClinicConfig, Doctor
    from receptionist.pgstore import PostgresStore

    db_name = "clinic_step5_tenant"
    url = pg_fresh_db(db_name)
    try:
        from receptionist.config import Settings as _Settings

        settings = _Settings()
        settings.database.url = url
        store = PostgresStore(url)
        store.ensure_schema()
        clinic_a = store.seed_default_clinic(settings)
        config_b = ClinicConfig(
            name="Second Clinic", phone="+91 90000 00001",
            address="2 Test Road", hours="Mon-Sat",
            consultation_fee="Rs. 500",
            doctors=[Doctor(name="Dr. Vikram Shah",
                            specialty="Pediatrician")],
            services=[], slot_minutes=30, work_start="09:00",
            work_end="19:00", working_days=[0, 1, 2, 3, 4, 5])
        clinic_b = store.create_clinic(config_b)
        scoped_b = store.for_clinic(clinic_b.id)
        from datetime import timedelta

        from receptionist.timeutil import now_in
        from tests.conftest import KOLKATA

        start = now_in(KOLKATA) + timedelta(hours=12)
        scoped_b.create_appointment(
            "Secret Patient", "9999999999", "Dr. Vikram Shah", "Checkup",
            start, start + timedelta(minutes=30), actor="owner@b.clinic")
        client, _headers, _app = authed_client(
            settings, role="owner", email="owner@a.clinic",
            clinic_id=clinic_a.id)
        rows = client.get("/api/appointments").json()
        assert all(r["patient_name"] != "Secret Patient" for r in rows)
        # And clinic A cannot cancel clinic B's booking by id.
        b_rows = scoped_b.list_appointments()
        assert len(b_rows) == 1
        assert client.delete(
            f"/api/appointments/{b_rows[0].id}").status_code == 404
        assert len(scoped_b.list_appointments()) == 1
    finally:
        pg_drop_db(db_name)
