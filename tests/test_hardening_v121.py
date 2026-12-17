"""v1.2.1 hardening slices: retention purge, consent/disclosure
surfacing, Twilio webhook signature verification, Stripe readiness
stub. All offline; fake tokens/keys only, never real credentials.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from receptionist.app import create_app
from receptionist.compliance_intl import compliance_readiness
from receptionist.config import ClinicConfig, Settings
from receptionist.growth import build_readiness
from receptionist.retention import (
    purge_expired_call_logs,
    resolve_retention_days,
    retention_policy,
)
from receptionist.twilio import sign_twilio, verify_twilio_signature
from tests.conftest import authed_client

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def _seed_call(store, created_at: datetime, phone="9876543210"):
    call_id = store.log_call(phone, [{"speaker": "patient", "text": "hi"}],
                             "booked")
    with store._lock:
        store._conn.execute(
            "UPDATE call_logs SET created_at = ? WHERE id = ?",
            (created_at.isoformat(), call_id))
        store._conn.commit()
    return call_id


# -- (a) retention config + purge -------------------------------------

def test_retention_country_default_and_clinic_override():
    assert resolve_retention_days(ClinicConfig(country="US")) == (
        90, "country_default")
    assert resolve_retention_days(ClinicConfig(country="IN")) == (
        90, "country_default")
    clinic = ClinicConfig(country="UK", retention_days=30)
    assert resolve_retention_days(clinic) == (30, "clinic_override")
    policy = retention_policy(clinic)
    assert policy["country"] == "UK"
    assert policy["retention_days"] == 30
    assert policy["source"] == "clinic_override"


def test_retention_days_config_validated():
    with pytest.raises(ValidationError):
        ClinicConfig(retention_days=0)
    with pytest.raises(ValidationError):
        ClinicConfig(retention_days=99999)


def test_purge_dry_run_then_execute_sqlite(store):
    clinic = ClinicConfig(country="US", retention_days=90)
    old = _seed_call(store, NOW - timedelta(days=91))
    boundary = _seed_call(store, NOW - timedelta(days=90))
    recent = _seed_call(store, NOW - timedelta(days=1))

    dry = purge_expired_call_logs(store, clinic, dry_run=True, now=NOW,
                                  actor="owner@test.clinic")
    assert dry["dry_run"] is True
    assert dry["matched"] == 1 and dry["deleted"] == 0
    assert dry["retention_days"] == 90
    assert {c["id"] for c in store.list_call_logs()} == {
        old, boundary, recent}

    done = purge_expired_call_logs(store, clinic, dry_run=False, now=NOW,
                                   actor="owner@test.clinic")
    assert done["matched"] == 1 and done["deleted"] == 1
    # Exactly at the cutoff is not *older* than retention: kept.
    assert {c["id"] for c in store.list_call_logs()} == {boundary, recent}
    # SQLite fallback has no audit table: reported honestly.
    assert done["audit_recorded"] is False


class _FakeStore:
    """Minimal store double: purge + audit, to prove the audit event."""

    def __init__(self):
        self.audits = []
        self.purged = []

    def purge_call_logs(self, cutoff, dry_run=True):
        self.purged.append((cutoff, dry_run))
        return 3

    def log_audit(self, **kwargs):
        self.audits.append(kwargs)


def test_purge_execute_writes_audit_event_without_pii():
    fake = _FakeStore()
    clinic = ClinicConfig(country="US")
    purge_expired_call_logs(fake, clinic, dry_run=True, now=NOW,
                            actor="owner@test.clinic", clinic_id=7)
    assert fake.audits == []  # dry-run writes no audit row
    result = purge_expired_call_logs(
        fake, clinic, dry_run=False, now=NOW,
        actor="owner@test.clinic", clinic_id=7)
    assert result["audit_recorded"] is True
    assert len(fake.audits) == 1
    audit = fake.audits[0]
    assert audit["action"] == "retention_purge_executed"
    assert audit["actor"] == "owner@test.clinic"
    assert audit["clinic_id"] == 7
    assert audit["details"]["deleted"] == 3
    assert audit["details"]["retention_days"] == 90
    assert "9876543210" not in json.dumps(audit)


def _retention_client(tmp_path, role="owner"):
    settings = Settings()
    settings.database.path = str(tmp_path / "retention.db")
    settings.clinic.country = "US"
    settings.clinic.retention_days = 90
    client, headers, app = authed_client(settings, role=role)
    return client, headers, app


def test_retention_purge_api_owner_only_dry_run_default(tmp_path):
    client, headers, app = _retention_client(tmp_path)
    store = app.state.store
    _seed_call(store, datetime.now(UTC) - timedelta(days=120))
    _seed_call(store, datetime.now(UTC) - timedelta(days=2))

    # Default is a dry run: counts, deletes nothing.
    resp = client.post("/api/retention/purge", json={}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["dry_run"] is True
    assert body["matched"] == 1 and body["deleted"] == 0
    assert body["country"] == "US" and body["retention_days"] == 90
    assert len(store.list_call_logs()) == 2

    resp = client.post("/api/retention/purge",
                       json={"dry_run": False}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["deleted"] == 1
    assert len(store.list_call_logs()) == 1

    client.headers.pop("Authorization", None)
    assert client.post("/api/retention/purge",
                       json={"dry_run": False}).status_code == 401


def test_retention_purge_api_forbidden_for_receptionist(tmp_path):
    client, headers, _app = _retention_client(tmp_path, role="receptionist")
    resp = client.post("/api/retention/purge",
                       json={"dry_run": False}, headers=headers)
    assert resp.status_code == 403


# -- (b) consent/disclosure surfaced ------------------------------------

def test_readiness_surfaces_consent_disclosure_and_retention():
    settings = Settings()
    settings.clinic.country = "US"
    readiness = build_readiness(settings, database_backend="sqlite")
    consent = readiness["consent_disclosure"]
    assert consent["enabled"] is True  # locale default: on
    assert consent["configured"] is False  # not explicitly set
    assert "recorded" in consent["disclosure_text"]
    assert readiness["retention"]["retention_days"] == 90
    assert readiness["retention"]["source"] == "country_default"
    keys = {c["key"]: c for c in readiness["checks"]}
    assert keys["consent_disclosure"]["status"] == "ready"
    assert keys["retention_purge"]["status"] == "ready"


def test_readiness_disclosure_disabled_blocks_live():
    settings = Settings()
    settings.clinic.disclosure_enabled = False
    settings.clinic.retention_days = 45
    readiness = build_readiness(settings, database_backend="sqlite")
    assert readiness["consent_disclosure"]["enabled"] is False
    assert readiness["consent_disclosure"]["configured"] is True
    assert readiness["retention"]["retention_days"] == 45
    assert readiness["retention"]["source"] == "clinic_override"
    keys = {c["key"]: c for c in readiness["checks"]}
    assert keys["consent_disclosure"]["status"] == "blocked"
    assert readiness["live_ready"] is False


def test_compliance_readiness_surfaces_consent_and_retention():
    result = compliance_readiness("UK", disclosure_enabled=True,
                                  retention_days=30)
    assert result["consent_disclosure"]["enabled"] is True
    assert result["consent_disclosure"]["configured"] is True
    assert result["consent_disclosure"]["disclosure_text"]
    assert result["retention"]["retention_days"] == 30
    assert result["retention"]["source"] == "clinic_override"
    # Still honest: contracts/agreements remain blockers.
    assert result["live_ready"] is False
    assert "Retention + deletion" in result["blockers"]

    default = compliance_readiness("US")
    assert default["consent_disclosure"]["enabled"] is True
    assert default["consent_disclosure"]["configured"] is False
    assert default["retention"]["retention_days"] == 90
    assert default["retention"]["source"] == "country_default"


# -- (c) Twilio webhook signature verification ---------------------------

TOKEN = "fake-twilio-token-for-tests"
URL = "http://testserver/voice"
PARAMS = {"CallSid": "CA123", "From": "+15125550100", "To": "+15125550199"}


def test_sign_twilio_matches_hand_computed_hmac_sha1():
    canonical = URL + "".join(f"{k}{PARAMS[k]}" for k in sorted(PARAMS))
    expected = base64.b64encode(hmac.new(
        TOKEN.encode(), canonical.encode(), hashlib.sha1).digest()).decode()
    assert sign_twilio(TOKEN, URL, PARAMS) == expected


def test_verify_twilio_accepts_and_rejects():
    good = {"x-twilio-signature": sign_twilio(TOKEN, URL, PARAMS)}
    assert verify_twilio_signature(TOKEN, URL, PARAMS, good) is True
    tampered = dict(PARAMS, From="+19999999999")
    assert verify_twilio_signature(TOKEN, URL, tampered, good) is False
    assert verify_twilio_signature(TOKEN, URL, PARAMS, {}) is False
    assert verify_twilio_signature(
        TOKEN, URL, PARAMS, {"x-twilio-signature": "bogus"}) is False
    # No token configured: dev/demo only, nothing to verify against.
    assert verify_twilio_signature(None, URL, PARAMS, {}) is True


def _twilio_client(tmp_path, token=TOKEN):
    settings = Settings()
    settings.database.path = str(tmp_path / "twilio.db")
    if token is not None:
        settings.twilio.auth_token = token
    return TestClient(create_app(settings), raise_server_exceptions=False)


def test_voice_webhook_rejects_unsigned_when_token_set(tmp_path):
    client = _twilio_client(tmp_path)
    assert client.post("/voice", data=PARAMS).status_code == 403
    sig = sign_twilio(TOKEN, URL, PARAMS)
    resp = client.post("/voice", data=PARAMS,
                       headers={"X-Twilio-Signature": sig})
    assert resp.status_code == 200
    assert "<Response>" in resp.text

    status_params = {"CallSid": "CA123", "CallStatus": "completed"}
    assert client.post("/voice/status",
                       data=status_params).status_code == 403
    sig = sign_twilio(TOKEN, "http://testserver/voice/status", status_params)
    resp = client.post("/voice/status", data=status_params,
                       headers={"X-Twilio-Signature": sig})
    assert resp.status_code == 200


def test_voice_webhook_open_in_demo_without_token(tmp_path):
    client = _twilio_client(tmp_path, token=None)
    assert client.post("/voice", data=PARAMS).status_code == 200


# -- (d) Stripe/payment readiness stub -----------------------------------

def test_stripe_readiness_booleans_only_no_charges():
    settings = Settings()
    readiness = build_readiness(settings, database_backend="sqlite")
    stripe = readiness["payments"]["stripe"]
    assert stripe == {"secret_key_configured": False,
                      "webhook_secret_configured": False,
                      "charges_enabled": False}
    keys = {c["key"]: c for c in readiness["checks"]}
    assert keys["stripe_payments"]["status"] == "demo"

    settings.stripe.secret_key = "sk_test_fake_value"
    settings.stripe.webhook_secret = "whsec_fake_value"
    readiness = build_readiness(settings, database_backend="sqlite")
    stripe = readiness["payments"]["stripe"]
    assert stripe["secret_key_configured"] is True
    assert stripe["webhook_secret_configured"] is True
    assert stripe["charges_enabled"] is False  # stub: never charges
    dumped = json.dumps(readiness)
    assert "sk_test_fake_value" not in dumped
    assert "whsec_fake_value" not in dumped
    keys = {c["key"]: c for c in readiness["checks"]}
    assert keys["stripe_payments"]["status"] == "ready"


def test_stripe_and_twilio_env_presence_loading(tmp_path, monkeypatch):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("clinic:\n  name: Test\n")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_fake_env")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_fake_env")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "fake-env-token")
    settings = Settings.load(cfg)
    assert settings.stripe.secret_key == "sk_test_fake_env"
    assert settings.stripe.webhook_secret == "whsec_fake_env"
    assert settings.twilio.auth_token == "fake-env-token"
    assert settings.twilio.verify_signature is True


def test_version_bumped_to_1_2_1():
    import receptionist

    assert receptionist.__version__ == "1.2.1"
