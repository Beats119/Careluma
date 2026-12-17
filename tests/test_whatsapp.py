"""Step 4: WhatsApp reminders — template send, opt-in, fallback,
delivery statuses, webhook verification.

The WhatsApp client is exercised against a fake HTTP transport (no
Meta network, no real WhatsApp Business account). The webhook and
audit tests need a real Postgres server and skip otherwise.
"""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from receptionist.app import create_app
from receptionist.auth import create_access_token
from receptionist.config import Settings
from receptionist.reminders import (
    dispatch_reminder,
    send_due_reminders_detailed,
)
from receptionist.sms import StubSmsSender
from receptionist.whatsapp import (
    APPOINTMENT_REMINDER_TEMPLATE,
    NotConfiguredError,
    WhatsAppClient,
    is_opt_out_text,
    verify_meta_signature,
)
from tests.conftest import (
    book,
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
    slot_within_lead,
)

DB_NAME = "clinic_step4_whatsapp"
APP_SECRET = "wa_app_secret_test"


class FakeResponse:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                "fake error", request=None, response=None)

    def json(self):
        return self._data


class FakeHttp:
    """Captures WhatsApp API calls; answers like Meta would."""

    def __init__(self, message_id="wamid.test123"):
        self.calls = []
        self.message_id = message_id

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return FakeResponse({"messages": [{"id": self.message_id}]})


class FailingHttp:
    """Meta is down / the token is bad: every send raises."""

    def post(self, url, json=None, headers=None, timeout=None):
        import httpx

        raise httpx.HTTPError("fake Meta outage")


class FailingSms:
    def send(self, phone, message):
        raise RuntimeError("fake SMS outage")


def _client(http=None):
    return WhatsAppClient("pnid_test123", "tok_test",
                          http_client=http or FakeHttp())


def _appt(store):
    slot = slot_within_lead()
    return book(store, "Dr. Ananya Rao", slot)


# -- template send -----------------------------------------------------------

def test_send_template_payload_shape(store):
    http = FakeHttp()
    client = _client(http)
    appt = _appt(store)
    message_id = client.send_appointment_reminder(appt, "Test Clinic")
    assert message_id == "wamid.test123"
    assert len(http.calls) == 1
    call = http.calls[0]
    assert call["url"] == (
        "https://graph.facebook.com/v21.0/pnid_test123/messages")
    assert call["headers"]["Authorization"] == "Bearer tok_test"
    body = call["json"]
    assert body["messaging_product"] == "whatsapp"
    assert body["recipient_type"] == "individual"
    assert body["to"] == "9876543210"
    assert body["type"] == "template"
    template = body["template"]
    assert template["name"] == "appointment_reminder"
    assert template["language"] == {"code": "en"}
    params = template["components"][0]["parameters"]
    # Parameter order matches the template text: patient, clinic,
    # doctor, date/time.
    from receptionist.slots import format_slot

    assert [p["text"] for p in params] == [
        "Test Patient", "Test Clinic", "Dr. Ananya Rao",
        format_slot(appt.start),
    ]
    assert all(p["type"] == "text" for p in params)
    assert template["components"][0]["type"] == "body"


def test_template_text_has_four_placeholders():
    assert APPOINTMENT_REMINDER_TEMPLATE.count("{{") == 4
    for n in ("{{1}}", "{{2}}", "{{3}}", "{{4}}"):
        assert n in APPOINTMENT_REMINDER_TEMPLATE
    assert "STOP" in APPOINTMENT_REMINDER_TEMPLATE


def test_whatsapp_client_not_configured():
    with pytest.raises(NotConfiguredError):
        WhatsAppClient(None, None)
    with pytest.raises(NotConfiguredError):
        WhatsAppClient("pnid", None)
    settings = Settings()
    with pytest.raises(NotConfiguredError):
        WhatsAppClient.from_settings(settings)


def test_whatsapp_client_from_env(monkeypatch):
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "pnid_env")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "tok_env")
    client = WhatsAppClient.from_env()
    assert client.phone_number_id == "pnid_env"
    assert client.configured is True
    monkeypatch.delenv("WHATSAPP_PHONE_NUMBER_ID")
    with pytest.raises(NotConfiguredError):
        WhatsAppClient.from_env()


def test_opt_in_helpers_fail_safe_without_store_support():
    """A store with no opt-in methods answers 'not opted in' and
    records nothing — never message on a missing record."""

    class BareStore:
        pass

    from receptionist.whatsapp import is_opted_in, set_opt_in

    assert is_opted_in(BareStore(), "9876543210") is False
    assert set_opt_in(BareStore(), "9876543210", True) is False


def test_meta_signature_verification():
    raw = b'{"object":"whatsapp_business_account"}'
    good = "sha256=" + hmac.new(
        APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    assert verify_meta_signature(raw, good, APP_SECRET) is True
    assert verify_meta_signature(raw, "sha256=deadbeef", APP_SECRET) is False
    assert verify_meta_signature(raw, None, APP_SECRET) is False
    assert verify_meta_signature(raw, good, None) is False
    assert verify_meta_signature(raw, "not-a-sha256-header",
                                 APP_SECRET) is False
    assert verify_meta_signature(b'{"tampered":true}', good,
                                 APP_SECRET) is False


def test_opt_out_words():
    assert is_opt_out_text("STOP") is True
    assert is_opt_out_text("  stop  ") is True
    assert is_opt_out_text("Unsubscribe") is True
    assert is_opt_out_text("OPT OUT") is True
    assert is_opt_out_text("thanks, see you then") is False
    assert is_opt_out_text("") is False
    assert is_opt_out_text(None) is False


# -- dispatcher: WhatsApp first, SMS fallback ---------------------------------

def test_dispatch_whatsapp_when_opted_in(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    sms = StubSmsSender()
    http = FakeHttp()
    result = dispatch_reminder(store, appt, "Test Clinic", sms,
                               _client(http))
    assert result.channel == "whatsapp"
    assert result.ok is True
    assert sms.sent == []  # SMS never attempted
    assert store.get_appointment(appt.id).reminder_sent is True


def test_dispatch_sms_when_not_opted_in(store):
    appt = _appt(store)
    sms = StubSmsSender()
    result = dispatch_reminder(store, appt, "Test Clinic", sms,
                               _client())
    assert result.channel == "sms"
    assert len(sms.sent) == 1


def test_dispatch_sms_when_opted_out(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    store.set_whatsapp_opt_in("9876543210", False)  # opted out again
    sms = StubSmsSender()
    http = FakeHttp()
    result = dispatch_reminder(store, appt, "Test Clinic", sms,
                               _client(http))
    assert result.channel == "sms"
    assert http.calls == []  # an opted-out number is never messaged


def test_dispatch_whatsapp_failure_falls_back_to_sms(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    sms = StubSmsSender()
    failing = WhatsAppClient("pnid_test123", "tok_test",
                             http_client=FailingHttp())
    result = dispatch_reminder(store, appt, "Test Clinic", sms, failing)
    assert result.channel == "sms"
    assert len(sms.sent) == 1
    assert store.get_appointment(appt.id).reminder_sent is True


def test_dispatch_both_channels_fail_stays_unreminded(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    failing = WhatsAppClient("pnid_test123", "tok_test",
                             http_client=FailingHttp())
    result = dispatch_reminder(store, appt, "Test Clinic", FailingSms(),
                               failing)
    assert result.channel == "failed"
    assert result.ok is False
    # Not marked sent: the next run retries it.
    assert store.get_appointment(appt.id).reminder_sent is False


def test_detailed_send_reports_channel_per_reminder(store):
    appt = _appt(store)
    store.set_whatsapp_opt_in("9876543210", True)
    sms = StubSmsSender()
    results = send_due_reminders_detailed(
        store, sms, "Test Clinic", whatsapp_client=_client())
    assert len(results) == 1
    assert results[0].appointment.id == appt.id
    assert results[0].channel == "whatsapp"


# -- CLI channel reporting ------------------------------------------------------

def test_cli_reminders_send_reports_channel(tmp_path, monkeypatch, capsys):
    """`reminders --send` prints the channel per reminder
    ([whatsapp] / [sms]) — the operator can see which channel
    carried each reminder without reading the audit log.
    Runs on Postgres: the SQLite fallback keeps opt-ins in memory
    only, so an opt-in set in the test process would not survive
    into the CLI's own store."""
    if not pg_server_available():
        pytest.skip(
            "no Postgres server at TEST_DATABASE_URL — start it with "
            "scripts/local_postgres.sh")
    import sys
    from datetime import timedelta

    from receptionist.cli import main as cli_main
    from receptionist.pgstore import PostgresStore
    from receptionist.timeutil import now_in
    from tests.conftest import KOLKATA
    from tests.test_cli import _write_config

    url = pg_fresh_db("clinic_step4_cli_wa")
    try:
        monkeypatch.setenv("DATABASE_URL", url)
        cfg = _write_config(tmp_path)
        store = PostgresStore(url)
        store.ensure_schema()
        from receptionist.config import Settings

        # Seed with the same config the CLI loads, so the CLI's
        # default clinic is the one the appointment belongs to.
        store.seed_default_clinic(Settings.load(str(cfg)))
        scoped = store.for_clinic(store.clinic_id)
        start = now_in(KOLKATA) + timedelta(hours=12)
        scoped.create_appointment(
            "Test Patient", "9876543210", "Dr. Ananya Rao", "Checkup",
            start, start + timedelta(minutes=30))
        scoped.set_whatsapp_opt_in("9876543210", True)
        # Step 5 (DV-52): Postgres fails closed — the template must
        # be registered approved before WhatsApp is attempted.
        scoped.register_template("appointment_reminder", "utility",
                                 "approved")
        store.close()
        # Fake WhatsApp (no Meta network): the CLI builds its client
        # from settings, so patch the builder to hand it the fake.
        monkeypatch.setattr(
            "receptionist.cli.build_whatsapp_client",
            lambda settings: WhatsAppClient(
                "pnid_test123", "tok_test", http_client=FakeHttp()))
        monkeypatch.setattr(
            sys, "argv",
            ["cli", "--config", str(cfg), "reminders", "--send"])
        cli_main()
        out = capsys.readouterr().out
        assert "[whatsapp]" in out
        assert "Sent 1 reminder(s)." in out
    finally:
        pg_drop_db("clinic_step4_cli_wa")


def test_cli_reminders_send_sms_channel_without_whatsapp(
        tmp_path, monkeypatch, capsys):
    import sys

    from receptionist.cli import main as cli_main
    from receptionist.db import Store
    from tests.test_cli import _write_config

    cfg = _write_config(tmp_path)
    store = Store(tmp_path / "cli.db")
    slot = slot_within_lead()
    book(store, "Dr. Ananya Rao", slot)
    store.close()
    monkeypatch.setattr(
        sys, "argv", ["cli", "--config", str(cfg), "reminders", "--send"])
    cli_main()
    out = capsys.readouterr().out
    assert "[sms]" in out
    assert "WhatsApp not configured" in out
    assert "Sent 1 reminder(s)." in out

@pytest.fixture(scope="module")
def wa_app():
    if not pg_server_available():
        pytest.skip(
            "no Postgres server at TEST_DATABASE_URL — start it with "
            "scripts/local_postgres.sh")
    url = pg_fresh_db(DB_NAME)
    settings = Settings()
    settings.database.url = url
    settings.whatsapp.phone_number_id = "pnid_test123"
    settings.whatsapp.access_token = "tok_test"
    settings.whatsapp.app_secret = APP_SECRET
    settings.whatsapp.verify_token = "verify_me_test"
    app = create_app(settings)
    store = app.state.store
    auth = app.state.auth_store
    auth.create_user("owner@test.clinic", "Secret123!", "owner",
                     store.clinic_id)
    from fastapi.testclient import TestClient

    with TestClient(app, raise_server_exceptions=False) as client:
        def headers(email):
            user = auth.get_by_email(email)
            return {"Authorization":
                    f"Bearer {create_access_token(user, app.state.jwt_secret)}"}

        yield client, headers, app, store
    store.close()
    pg_drop_db(DB_NAME)


def _sign_meta(raw: bytes) -> str:
    return "sha256=" + hmac.new(
        APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()


def _post_wa(client, payload: dict, secret: str = APP_SECRET):
    raw = json.dumps(payload).encode()
    return client.post("/whatsapp/webhook", content=raw,
                       headers={"x-hub-signature-256": _sign_meta(raw),
                                "content-type": "application/json"})


def _wa_payload(**overrides):
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": "pnid_test123"},
        "statuses": [{
            "id": "wamid.test123", "status": "delivered",
            "timestamp": "1790000000", "recipient_id": "919876543210",
        }],
    }
    value.update(overrides)
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "waba_test",
                       "changes": [{"field": "messages", "value": value}]}]}


def test_whatsapp_verify_handshake(wa_app):
    client, _headers, _app, _store = wa_app
    response = client.get(
        "/whatsapp/webhook?hub.mode=subscribe"
        "&hub.verify_token=verify_me_test&hub.challenge=chall123")
    assert response.status_code == 200
    assert response.text == "chall123"
    response = client.get(
        "/whatsapp/webhook?hub.mode=subscribe"
        "&hub.verify_token=wrong&hub.challenge=chall123")
    assert response.status_code == 403


def test_whatsapp_delivery_status_audit(wa_app):
    client, _headers, _app, store = wa_app
    response = _post_wa(client, _wa_payload())
    assert response.status_code == 200
    assert response.json()["statuses"] == 1
    audit = store.for_clinic(store.clinic_id).list_audit()
    rows = [r for r in audit
            if r["action"] == "reminder_delivery_status"]
    assert rows
    assert rows[0]["details"]["status"] == "delivered"
    assert rows[0]["details"]["channel"] == "whatsapp"
    # The recipient phone is masked in the audit row.
    assert "919876543210" not in json.dumps(rows[0]["details"])
    assert "******3210" in json.dumps(rows[0]["details"])


def test_whatsapp_failed_delivery_audited(wa_app):
    client, _headers, _app, store = wa_app
    payload = _wa_payload(statuses=[{
        "id": "wamid.failed1", "status": "failed",
        "timestamp": "1790000000", "recipient_id": "919876543210",
        "errors": [{"code": 131047, "title": "Re-engagement message"}],
    }])
    response = _post_wa(client, payload)
    assert response.status_code == 200
    audit = store.for_clinic(store.clinic_id).list_audit()
    rows = [r for r in audit
            if r["action"] == "reminder_delivery_failed"]
    assert rows
    assert rows[0]["details"]["message_id"] == "wamid.failed1"


def test_whatsapp_stop_reply_opts_out(wa_app):
    client, _headers, _app, store = wa_app
    scoped = store.for_clinic(store.clinic_id)
    scoped.set_whatsapp_opt_in("919876543210", True)
    assert scoped.get_whatsapp_opt_in("919876543210") is True
    payload = _wa_payload(messages=[{
        "from": "919876543210", "id": "wamid.in1", "timestamp": "1790000000",
        "text": {"body": "STOP"}, "type": "text",
    }], statuses=[])
    response = _post_wa(client, payload)
    assert response.status_code == 200
    assert response.json()["opt_outs"] == 1
    assert scoped.get_whatsapp_opt_in("919876543210") is False
    # A non-STOP reply does not opt anyone out.
    scoped.set_whatsapp_opt_in("919876543210", True)
    payload = _wa_payload(messages=[{
        "from": "919876543210", "id": "wamid.in2", "timestamp": "1790000000",
        "text": {"body": "Thanks, see you then"}, "type": "text",
    }], statuses=[])
    _post_wa(client, payload)
    assert scoped.get_whatsapp_opt_in("919876543210") is True


def test_whatsapp_webhook_bad_signature_rejected(wa_app):
    client, _headers, _app, _store = wa_app
    raw = json.dumps(_wa_payload()).encode()
    response = client.post(
        "/whatsapp/webhook", content=raw,
        headers={"x-hub-signature-256": "sha256=deadbeef",
                 "content-type": "application/json"})
    assert response.status_code == 401


def test_whatsapp_webhook_malformed_body_400(wa_app):
    client, _headers, _app, _store = wa_app
    raw = b"{not json"
    response = client.post(
        "/whatsapp/webhook", content=raw,
        headers={"x-hub-signature-256": _sign_meta(raw),
                 "content-type": "application/json"})
    assert response.status_code == 400


def test_whatsapp_webhook_unconfigured_secret_503(wa_app, monkeypatch):
    client, _headers, app, _store = wa_app
    monkeypatch.setattr(app.state.settings.whatsapp, "app_secret", None)
    response = _post_wa(client, _wa_payload())
    assert response.status_code == 503


def test_whatsapp_dispatch_audit_row_on_postgres(wa_app):
    _client_fixture, _headers, _app, store = wa_app
    scoped = store.for_clinic(store.clinic_id)
    # Book through the store directly (valid slot, inside lead).
    from datetime import timedelta

    from receptionist.timeutil import now_in
    from tests.conftest import KOLKATA

    start = now_in(KOLKATA) + timedelta(hours=12)
    appt = scoped.create_appointment(
        "Riya Sharma", "9876543210", "Dr. Ananya Rao", "Fever", start,
        start + timedelta(minutes=30), actor="owner@test.clinic")
    scoped.set_whatsapp_opt_in("9876543210", True)
    # Step 5: on Postgres the template registry is authoritative —
    # WhatsApp is attempted only for an approved template.
    scoped.register_template("appointment_reminder", "utility", "approved")
    http = FakeHttp()
    result = dispatch_reminder(scoped, appt, "Test Clinic",
                               StubSmsSender(), _client(http))
    assert result.channel == "whatsapp"
    audit = scoped.list_audit()
    rows = [r for r in audit if r["action"] == "reminder_sent"]
    assert rows
    assert rows[0]["details"]["channel"] == "whatsapp"
