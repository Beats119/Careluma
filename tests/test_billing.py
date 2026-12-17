"""Step 4: Razorpay billing — signature, lifecycle, gating, API.

Pure-unit tests (signature, state machine, fake SDK client) run
anywhere. The webhook / gating / subscribe tests need a real
Postgres server and skip otherwise (same pattern as Step 3).

No real Razorpay account exists: webhooks are built by hand and
signed with the test secret, and the subscribe flow uses a fake SDK
client. A live account, real plan id and real webhook deliveries
are still untested — see README "Still untested live".
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest

from receptionist import billing
from receptionist.app import create_app
from receptionist.auth import create_access_token
from receptionist.config import Settings
from receptionist.mcp_server import ClinicTools
from receptionist.sms import StubSmsSender
from tests.conftest import (
    next_working_day,
    pg_drop_db,
    pg_fresh_db,
    pg_server_available,
)

DB_NAME = "clinic_step4_billing"
WEBHOOK_SECRET = "whsec_test_step4"
SUB_ID = "sub_step4test123"


# -- pure unit tests (no database) ------------------------------------------

def _sign(secret: str, raw: bytes) -> str:
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def test_webhook_signature_valid_accepted():
    raw = b'{"id":"evt_1","event":"subscription.activated"}'
    assert billing.verify_webhook_signature(
        raw, _sign(WEBHOOK_SECRET, raw), WEBHOOK_SECRET) is True


def test_webhook_signature_wrong_secret_rejected():
    raw = b'{"id":"evt_1"}'
    assert billing.verify_webhook_signature(
        raw, _sign("someone-elses-secret", raw), WEBHOOK_SECRET) is False


def test_webhook_signature_missing_and_tampered_rejected():
    raw = b'{"id":"evt_1"}'
    assert billing.verify_webhook_signature(raw, None, WEBHOOK_SECRET) is False
    assert billing.verify_webhook_signature(raw, "", WEBHOOK_SECRET) is False
    assert billing.verify_webhook_signature(raw, _sign(WEBHOOK_SECRET, raw),
                                            None) is False
    tampered = b'{"id":"evt_1","event":"subscription.cancelled"}'
    assert billing.verify_webhook_signature(
        tampered, _sign(WEBHOOK_SECRET, raw), WEBHOOK_SECRET) is False


def test_transition_status_matrix():
    assert billing.transition_status("created",
                                     "subscription.activated") == "active"
    assert billing.transition_status("active",
                                     "subscription.charged") == "active"
    assert billing.transition_status("active",
                                     "payment.failed") == "past_due"
    assert billing.transition_status("past_due",
                                     "subscription.charged") == "active"
    assert billing.transition_status("active",
                                     "subscription.cancelled") == "cancelled"
    assert billing.transition_status("active",
                                     "subscription.completed") == "expired"
    # payment.captured moves no status; unknown events move none.
    assert billing.transition_status("active",
                                     "payment.captured") is None
    assert billing.transition_status("active",
                                     "invoice.paid") is None
    # A failed payment for a clinic that never subscribed changes nothing.
    assert billing.transition_status("not_configured",
                                     "payment.failed") is None


def test_gating_matrix():
    active = billing.SubscriptionState(status="active", active=True)
    past_due = billing.SubscriptionState(
        status="past_due",
        grace_until=datetime.now(UTC) + timedelta(days=3))
    past_grace = billing.SubscriptionState(
        status="past_due",
        grace_until=datetime.now(UTC) - timedelta(hours=1))
    assert billing.is_service_allowed(active, True) is True
    assert billing.is_service_allowed(past_due, True) is True
    assert billing.is_service_allowed(past_grace, True) is False
    assert billing.is_service_allowed(
        billing.SubscriptionState(status="cancelled"), True) is False
    assert billing.is_service_allowed(
        billing.SubscriptionState(status="not_configured"), True) is False
    # Demo mode (enforced=False) never gates — the scripted demo
    # keeps working with zero keys.
    assert billing.is_service_allowed(
        billing.SubscriptionState(status="not_configured"), False) is True
    assert billing.is_service_allowed(
        billing.SubscriptionState(status="cancelled"), False) is True


def test_gated_refusal_message_names_remedy():
    message = billing.gated_refusal_message("Test Clinic")
    assert "Test Clinic" in message
    assert "subscription" in message.lower()
    assert "renew" in message.lower()


class _FakePlan:
    def __init__(self):
        self.created = []

    def create(self, data):
        self.created.append(data)
        return {"id": "plan_fake123"}


class _FakeSubscription:
    def __init__(self):
        self.created = []

    def create(self, data):
        self.created.append(data)
        return {"id": "sub_fake123",
                "short_url": "https://rzp.io/i/fake123",
                "status": "created"}


class _FakeRazorpay:
    def __init__(self):
        self.plan = _FakePlan()
        self.subscription = _FakeSubscription()


def test_razorpay_client_uses_configured_plan_id():
    fake = _FakeRazorpay()
    client = billing.RazorpayClient("key_id", "key_secret",
                                    plan_id="plan_existing",
                                    _client=fake)
    result = client.create_subscription()
    assert result["subscription_id"] == "sub_fake123"
    assert result["short_url"] == "https://rzp.io/i/fake123"
    assert fake.plan.created == []  # no plan created when one is set
    assert fake.subscription.created[0]["plan_id"] == "plan_existing"
    assert fake.subscription.created[0]["total_count"] == 120


def test_razorpay_client_creates_plan_when_unset():
    fake = _FakeRazorpay()
    client = billing.RazorpayClient("key_id", "key_secret", _client=fake)
    plan_id = client.ensure_plan()
    assert plan_id == "plan_fake123"
    assert fake.plan.created[0]["item"]["amount"] == 500_000
    assert fake.plan.created[0]["item"]["currency"] == "INR"
    assert fake.plan.created[0]["period"] == "monthly"


def test_razorpay_client_not_configured_fails_closed():
    with pytest.raises(billing.NotConfiguredError):
        billing.RazorpayClient(None, None)
    with pytest.raises(billing.NotConfiguredError):
        billing.RazorpayClient("key_id", None)


def test_subscription_state_in_grace_property():
    in_grace = billing.SubscriptionState(
        status="past_due",
        grace_until=datetime.now(UTC) + timedelta(days=2))
    assert in_grace.in_grace is True
    out_of_grace = billing.SubscriptionState(
        status="past_due",
        grace_until=datetime.now(UTC) - timedelta(hours=1))
    assert out_of_grace.in_grace is False
    assert billing.SubscriptionState(status="active").in_grace is False
    assert billing.SubscriptionState(
        status="past_due", grace_until=None).in_grace is False


def test_razorpay_client_builds_real_sdk_object_without_network():
    # Constructing the SDK client performs no network call; this
    # covers the non-injected construction path.
    client = billing.RazorpayClient("rzp_test_key", "rzp_test_secret")
    assert client.configured is True
    assert client.key_id == "rzp_test_key"


def test_unix_to_dt():
    assert billing._unix_to_dt(None) is None
    assert billing._unix_to_dt(1790000000) == datetime.fromtimestamp(
        1790000000, tz=UTC)
    assert billing._unix_to_dt("not-a-number") is None


class _FakeBillingStore:
    """Minimal duck-typed store for apply_webhook_event unit tests."""

    def __init__(self):
        self.events: dict = {}
        self.states = {1: {"status": "active", "active": True,
                           "subscription_id": "sub_x",
                           "current_period_end": None,
                           "past_due_since": None, "grace_until": None}}
        self.audits: list = []

    def get_billing_event(self, event_id):
        return self.events.get(event_id)

    def record_billing_event(self, clinic_id, event_id, event_type,
                             subscription_id, payload):
        self.events[event_id] = {"clinic_id": clinic_id}
        return 1

    def get_clinic_by_subscription_id(self, subscription_id):
        return 1 if subscription_id == "sub_x" else None

    def for_clinic(self, clinic_id):
        return self

    def get_subscription_state(self, clinic_id):
        return self.states[clinic_id]

    def update_subscription(self, clinic_id, **fields):
        self.states[clinic_id].update(fields)
        return self.states[clinic_id]

    def log_audit(self, **kwargs):
        self.audits.append(kwargs)


def test_apply_webhook_event_rejects_bad_store():
    with pytest.raises(billing.BillingError):
        billing.apply_webhook_event(object(), {"id": "evt_1",
                                              "event": "payment.failed"})
    with pytest.raises(billing.BillingError):
        billing.apply_webhook_event(
            _FakeBillingStore(), {"event": "payment.failed"})


def test_apply_webhook_event_payment_captured_recorded_only():
    store = _FakeBillingStore()
    result = billing.apply_webhook_event(store, {
        "id": "evt_cap1", "event": "payment.captured",
        "payment": {"entity": {"id": "pay_1",
                               "subscription_id": "sub_x"}}})
    assert result == {"applied": True, "clinic_id": 1, "status": "active",
                      "reason": "recorded only"}
    assert store.states[1]["status"] == "active"


def test_apply_webhook_event_payment_without_subscription_ignored():
    store = _FakeBillingStore()
    result = billing.apply_webhook_event(store, {
        "id": "evt_nosub", "event": "payment.failed",
        "payment": {"entity": {"id": "pay_1"}}})
    assert result["applied"] is False
    assert result["reason"] == "unknown subscription"
    assert store.events["evt_nosub"] is not None


# -- Postgres fixture ---------------------------------------------------------

@pytest.fixture(scope="module")
def step4_app():
    if not pg_server_available():
        pytest.skip(
            "no Postgres server at TEST_DATABASE_URL — start it with "
            "scripts/local_postgres.sh")
    url = pg_fresh_db(DB_NAME)
    settings = Settings()
    settings.database.url = url
    settings.billing.key_id = "rzp_test_key"
    settings.billing.key_secret = "rzp_test_secret"
    settings.billing.webhook_secret = WEBHOOK_SECRET
    settings.billing.enforced = False
    app = create_app(settings)
    store = app.state.store
    auth = app.state.auth_store
    auth.create_user("owner@test.clinic", "Secret123!", "owner",
                     store.clinic_id)
    auth.create_user("recept@test.clinic", "Secret123!", "receptionist",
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


def _body(slot, doctor="Dr. Ananya Rao"):
    return {"patient_name": "Riya Sharma", "phone": "9876543210",
            "doctor": doctor, "reason": "Fever",
            "start": slot.isoformat()}


def _event(event_id: str, event: str, sub_id: str = SUB_ID) -> dict:
    """A Razorpay-shaped webhook payload (hand-built, signed in the
    test — no real Razorpay account)."""
    payload: dict = {"id": event_id, "event": event,
                     "created_at": 1790000000}
    if event.startswith("subscription"):
        payload["subscription"] = {"entity": {
            "id": sub_id, "status": "active",
            "current_start": 1790000000, "current_end": 1792600000,
            "customer_id": "cust_step4"}}
    else:
        payload["payment"] = {"entity": {
            "id": "pay_step4", "subscription_id": sub_id,
            "status": "failed" if event == "payment.failed" else "captured"}}
    return payload


def _post_webhook(client, payload: dict, secret: str = WEBHOOK_SECRET,
                  raw: bytes | None = None):
    body = raw if raw is not None else json.dumps(payload).encode()
    return client.post(
        "/razorpay/webhook", content=body,
        headers={"x-razorpay-signature": _sign(secret, body),
                 "content-type": "application/json"})


def _set_subscription(store, status: str, sub_id: str | None = SUB_ID,
                      **extra):
    store.for_clinic(store.clinic_id).update_subscription(
        store.clinic_id, status=status, subscription_id=sub_id,
        active=(status == "active"), **extra)


# -- webhook endpoint ---------------------------------------------------------

def test_webhook_activated_flips_subscription_active(step4_app):
    client, headers, _app, store = step4_app
    _set_subscription(store, "created")
    response = _post_webhook(
        client, _event("evt_step4_act", "subscription.activated"))
    assert response.status_code == 200
    assert response.json()["applied"] is True
    assert response.json()["status"] == "active"
    settings = client.get("/api/clinic/settings",
                          headers=headers("owner@test.clinic")).json()
    assert settings["subscription_active"] is True
    assert settings["subscription_status"] == "active"
    assert settings["subscription_id"] == SUB_ID
    assert settings["current_period_end"] is not None
    billing_info = client.get("/api/billing",
                              headers=headers("owner@test.clinic")).json()
    assert billing_info["status"] == "active"
    assert billing_info["configured"] is True
    assert billing_info["plan_amount_paise"] == 500_000
    assert billing_info["setup_fee_paise"] == 1_500_000
    assert any(e["event_type"] == "subscription.activated"
               for e in billing_info["events"])


def test_webhook_activated_with_minimal_entity(step4_app):
    client, headers, _app, store = step4_app
    _set_subscription(store, "created")
    # Clear any period end left by earlier tests, then activate with
    # an entity carrying no current_end / customer_id: the clinic
    # still activates, with no period end recorded (covers the None
    # paths in the webhook handler).
    store.for_clinic(store.clinic_id).update_subscription(
        store.clinic_id, current_period_end=None,
        razorpay_customer_id=None)
    # No current_end / customer_id in the entity: the clinic still
    # activates, with no period end recorded (covers the None paths).
    payload = {"id": "evt_step4_act_min",
               "event": "subscription.activated",
               "subscription": {"entity": {"id": SUB_ID}}}
    response = _post_webhook(client, payload)
    assert response.status_code == 200
    assert response.json()["status"] == "active"
    settings = client.get("/api/clinic/settings",
                          headers=headers("owner@test.clinic")).json()
    assert settings["subscription_active"] is True
    assert settings["current_period_end"] is None


def test_webhook_replayed_event_id_ignored(step4_app):
    client, _headers, _app, store = step4_app
    payload = _event("evt_step4_replay", "subscription.charged")
    first = _post_webhook(client, payload)
    assert first.status_code == 200
    assert first.json()["applied"] is True
    second = _post_webhook(client, payload)
    assert second.status_code == 200
    assert second.json()["applied"] is False
    assert second.json()["reason"] == "duplicate"
    events = store.for_clinic(store.clinic_id).list_billing_events(
        store.clinic_id)
    assert len([e for e in events
                if e["event_id"] == "evt_step4_replay"]) == 1


def test_webhook_wrong_signature_rejected(step4_app):
    client, _headers, _app, _store = step4_app
    response = _post_webhook(
        client, _event("evt_step4_bad_sig", "subscription.activated"),
        secret="wrong-secret")
    assert response.status_code == 401
    # No signature at all is also rejected.
    payload = _event("evt_step4_no_sig", "subscription.activated")
    response = client.post(
        "/razorpay/webhook", content=json.dumps(payload).encode(),
        headers={"content-type": "application/json"})
    assert response.status_code == 401


def test_webhook_malformed_body_400(step4_app):
    client, _headers, _app, _store = step4_app
    raw = b"{not json"
    response = client.post(
        "/razorpay/webhook", content=raw,
        headers={"x-razorpay-signature": _sign(WEBHOOK_SECRET, raw),
                 "content-type": "application/json"})
    assert response.status_code == 400
    # A body without an event id cannot be deduplicated: refused.
    response = _post_webhook(client, {"event": "subscription.activated"})
    assert response.status_code == 400


def test_webhook_unknown_subscription_recorded_not_applied(step4_app):
    client, _headers, _app, store = step4_app
    response = _post_webhook(
        client, _event("evt_step4_unknown", "subscription.activated",
                       sub_id="sub_never_seen"))
    assert response.status_code == 200
    assert response.json()["applied"] is False
    assert response.json()["reason"] == "unknown subscription"
    assert store.get_billing_event("evt_step4_unknown") is not None


def test_webhook_unconfigured_secret_fails_closed(step4_app, monkeypatch):
    client, _headers, app, _store = step4_app
    monkeypatch.setattr(app.state.settings.billing, "webhook_secret", None)
    response = _post_webhook(
        client, _event("evt_step4_nosecret", "subscription.activated"))
    assert response.status_code == 503


# -- lifecycle: failed payment -> past-due -> grace -> gated -----------------

def test_payment_failed_past_due_then_grace_then_gated(step4_app):
    client, headers, app, store = step4_app
    settings = app.state.settings
    _set_subscription(store, "active")
    response = _post_webhook(
        client, _event("evt_step4_failed", "payment.failed"))
    assert response.status_code == 200
    assert response.json()["status"] == "past_due"
    payload = client.get("/api/clinic/settings",
                         headers=headers("owner@test.clinic")).json()
    assert payload["subscription_status"] == "past_due"
    assert payload["subscription_active"] is False
    assert payload["grace_until"] is not None
    # Inside the 7-day grace window, service still works.
    settings.billing.enforced = True
    try:
        slot = next_working_day()
        response = client.post("/api/appointments", json=_body(slot),
                               headers=headers("owner@test.clinic"))
        assert response.status_code == 200
        # Past the grace window, booking is refused with 402.
        store.for_clinic(store.clinic_id).update_subscription(
            store.clinic_id, grace_until=datetime.now(UTC) - timedelta(hours=1))
        slot2 = next_working_day(days_ahead=2)
        response = client.post("/api/appointments", json=_body(slot2),
                               headers=headers("owner@test.clinic"))
        assert response.status_code == 402
        assert "subscription" in response.json()["detail"].lower()
        assert "renew" in response.json()["detail"].lower()
        # Rescheduling is gated too; cancelling is not (it frees a slot).
        appt_id = client.get(
            "/api/appointments",
            headers=headers("owner@test.clinic")).json()[0]["id"]
        response = client.patch(
            f"/api/appointments/{appt_id}",
            json={"start": next_working_day(days_ahead=3).isoformat()},
            headers=headers("owner@test.clinic"))
        assert response.status_code == 402
        response = client.delete(
            f"/api/appointments/{appt_id}",
            headers=headers("owner@test.clinic"))
        assert response.status_code == 200
        # The voice paths refuse politely instead of answering.
        response = client.post(
            "/voice", data={"CallSid": "CAgated1",
                            "From": "+919876543210"})
        assert response.status_code == 200
        assert "subscription is currently inactive" in response.text
        assert "<Gather" not in response.text
        response = client.post(
            "/plivo/answer",
            data={"CallUUID": "gated-uuid-1", "From": "+919876543210",
                  "To": "+919999999999"})
        assert response.status_code == 200
        assert "subscription is currently inactive" in response.text
        assert "<Hangup" in response.text
        assert "/plivo/stream" not in response.text
    finally:
        settings.billing.enforced = False
    # A successful charge brings the clinic back to active.
    response = _post_webhook(
        client, _event("evt_step4_recharged", "subscription.charged"))
    assert response.json()["status"] == "active"
    settings = client.get("/api/clinic/settings",
                          headers=headers("owner@test.clinic")).json()
    assert settings["subscription_status"] == "active"
    assert settings["grace_until"] is None


def test_cancelled_and_completed_end_service(step4_app):
    client, headers, app, store = step4_app
    _set_subscription(store, "active")
    response = _post_webhook(
        client, _event("evt_step4_cancel", "subscription.cancelled"))
    assert response.json()["status"] == "cancelled"
    app.state.settings.billing.enforced = True
    try:
        response = client.post(
            "/api/appointments", json=_body(next_working_day()),
            headers=headers("owner@test.clinic"))
        assert response.status_code == 402
    finally:
        app.state.settings.billing.enforced = False
    _set_subscription(store, "active")
    response = _post_webhook(
        client, _event("evt_step4_complete", "subscription.completed"))
    assert response.json()["status"] == "expired"
    payload = client.get("/api/clinic/settings",
                         headers=headers("owner@test.clinic")).json()
    assert payload["subscription_status"] == "expired"


def test_demo_mode_bypass_unconfigured_clinic_books(step4_app):
    client, headers, app, store = step4_app
    assert app.state.settings.billing.enforced is False
    _set_subscription(store, "not_configured", sub_id=None)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(days_ahead=4)),
                           headers=headers("owner@test.clinic"))
    assert response.status_code == 200


# -- settings read-only + subscribe ------------------------------------------

def test_settings_patch_cannot_flip_subscription(step4_app):
    client, headers, _app, store = step4_app
    _set_subscription(store, "not_configured", sub_id=None)
    # Subscription fields in the PATCH body are ignored entirely.
    response = client.patch(
        "/api/clinic/settings",
        json={"work_end": "18:00", "subscription_active": True,
              "subscription_status": "active",
              "subscription_id": "sub_forged"},
        headers=headers("owner@test.clinic"))
    assert response.status_code == 200
    assert response.json()["work_end"] == "18:00"
    assert response.json()["subscription_active"] is False
    assert response.json()["subscription_status"] == "not_configured"
    assert response.json()["subscription_id"] is None
    # A PATCH carrying only subscription fields changes nothing.
    response = client.patch(
        "/api/clinic/settings",
        json={"subscription_active": True},
        headers=headers("owner@test.clinic"))
    assert response.status_code == 422
    assert client.get("/api/clinic/settings",
                      headers=headers("owner@test.clinic")
                      ).json()["subscription_status"] == "not_configured"


def test_billing_endpoint_owner_only(step4_app):
    client, headers, _app, _store = step4_app
    assert client.get("/api/billing",
                      headers=headers("recept@test.clinic")).status_code == 403
    assert client.post("/api/billing/subscribe",
                       headers=headers("recept@test.clinic")).status_code == 403


def test_subscribe_not_configured_503(step4_app, monkeypatch):
    client, headers, app, _store = step4_app
    monkeypatch.setattr(app.state.settings.billing, "key_id", None)
    response = client.post("/api/billing/subscribe",
                           headers=headers("owner@test.clinic"))
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"].lower()


def test_subscribe_with_fake_client_creates_but_not_active(
        step4_app, monkeypatch):
    client, headers, _app, store = step4_app
    _set_subscription(store, "not_configured", sub_id=None)
    fake = _FakeRazorpay()

    def _fake_client(settings):
        return billing.RazorpayClient(
            "key_id", "key_secret", plan_id="plan_existing", _client=fake)

    monkeypatch.setattr(billing, "build_razorpay_client", _fake_client)
    response = client.post("/api/billing/subscribe",
                           headers=headers("owner@test.clinic"))
    assert response.status_code == 200
    assert response.json()["subscription_id"] == "sub_fake123"
    assert response.json()["short_url"] == "https://rzp.io/i/fake123"
    # Creating the subscription does NOT mark the clinic active —
    # only the activated webhook does.
    payload = client.get("/api/clinic/settings",
                         headers=headers("owner@test.clinic")).json()
    assert payload["subscription_status"] == "created"
    assert payload["subscription_active"] is False
    assert payload["subscription_id"] == "sub_fake123"


def test_mcp_tools_gated_when_past_due_beyond_grace(step4_app):
    _client, _headers, app, store = step4_app
    _set_subscription(store, "past_due", grace_until=(
        datetime.now(UTC) - timedelta(hours=1)))
    app.state.settings.billing.enforced = True
    try:
        tools = ClinicTools(app.state.settings, app.state.store,
                            app.state.auth_store, app.state.jwt_secret,
                            sms_sender=StubSmsSender())
        user_row = app.state.auth_store.get_by_email("owner@test.clinic")
        from receptionist.auth import TokenUser

        user = TokenUser(id=user_row.id, email=user_row.email,
                         role=user_row.role, clinic_id=user_row.clinic_id)
        with pytest.raises(ValueError, match="subscription"):
            asyncio.run(tools.book_appointment(
                user, "Riya Sharma", "9876543210", "Dr. Ananya Rao",
                "Fever", next_working_day(days_ahead=5).isoformat()))
        # Read-only tools are not gated.
        slots = asyncio.run(tools.list_free_slots(
            user, "Dr. Ananya Rao",
            next_working_day(days_ahead=5).date().isoformat()))
        assert slots["doctor"] == "Dr. Ananya Rao"
    finally:
        app.state.settings.billing.enforced = False


def test_booking_opt_in_recorded(step4_app):
    client, headers, _app, store = step4_app
    _set_subscription(store, "active")
    slot = next_working_day(days_ahead=6)
    body = _body(slot)
    body["whatsapp_opt_in"] = True
    response = client.post("/api/appointments", json=body,
                           headers=headers("owner@test.clinic"))
    assert response.status_code == 200
    scoped = store.for_clinic(store.clinic_id)
    assert scoped.get_whatsapp_opt_in("9876543210") is True
    # A booking without the flag does not opt anyone in.
    body2 = _body(next_working_day(days_ahead=7))
    body2["phone"] = "9876500000"
    response = client.post("/api/appointments", json=body2,
                           headers=headers("owner@test.clinic"))
    assert response.status_code == 200
    assert scoped.get_whatsapp_opt_in("9876500000") is False
