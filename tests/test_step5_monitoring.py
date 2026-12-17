"""Step 5: monitoring — Prometheus /metrics, Sentry scrubbing."""

from __future__ import annotations

import re

from prometheus_client import generate_latest

from receptionist.config import Settings
from receptionist.sentry import init_sentry, scrub_event
from tests.conftest import authed_client, next_working_day


def _metric_value(text: str, name: str, labels: str = "") -> float | None:
    """Parse one ``name{labels} value`` (or label-less ``name value``)
    sample out of Prometheus text output. None when absent."""
    brace = r"\{" + re.escape(labels) + r"\}" if labels else r"(?:\{[^}]*\})?"
    pattern = re.compile(
        r"^" + re.escape(name) + brace + r" ([0-9.e+]+)$", re.MULTILINE)
    match = pattern.search(text)
    return float(match.group(1)) if match else None


def _client(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "metrics.db")
    client, headers, _app = authed_client(settings)
    return client, headers


def _metrics_text(client) -> str:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    return response.text


def test_metrics_endpoint_exposes_http_and_booking_series(tmp_path):
    client, _ = _client(tmp_path)
    text = _metrics_text(client)
    assert "http_requests_total" in text
    assert "http_request_duration_seconds" in text
    assert "bookings_created_total" in text
    assert "webhook_total" in text
    assert "reminder_sends_total" in text
    assert "call_outcomes_total" in text
    assert "stt_latency_seconds" in text
    assert "llm_latency_seconds" in text


def test_booking_moves_bookings_created_counter(tmp_path):
    client, headers = _client(tmp_path)
    before = _metric_value(_metrics_text(client), "bookings_created_total")
    slot = next_working_day()
    response = client.post("/api/appointments", json={
        "patient_name": "Riya Sharma", "phone": "9876543210",
        "doctor": "Dr. Ananya Rao", "reason": "Fever",
        "start": slot.isoformat(),
    }, headers=headers)
    assert response.status_code == 200
    after = _metric_value(_metrics_text(client), "bookings_created_total")
    assert after == (before or 0) + 1


def test_conflict_moves_conflict_counter(tmp_path):
    client, headers = _client(tmp_path)
    slot = next_working_day()
    body = {"patient_name": "Riya Sharma", "phone": "9876543210",
            "doctor": "Dr. Ananya Rao", "reason": "Fever",
            "start": slot.isoformat()}
    assert client.post("/api/appointments", json=body,
                       headers=headers).status_code == 200
    before = _metric_value(_metrics_text(client),
                           "booking_conflicts_total")
    assert client.post("/api/appointments", json=body,
                       headers=headers).status_code == 409
    after = _metric_value(_metrics_text(client), "booking_conflicts_total")
    assert after == (before or 0) + 1


def test_failed_webhook_moves_webhook_failure_counter(tmp_path):
    # No Razorpay secret is configured, so the webhook is refused
    # (503) — and the failure counter must move.
    client, _ = _client(tmp_path)
    before = _metric_value(
        _metrics_text(client), "webhook_total",
        'provider="razorpay",status="failure"')
    response = client.post("/razorpay/webhook", content=b"{}",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 503
    after = _metric_value(
        _metrics_text(client), "webhook_total",
        'provider="razorpay",status="failure"')
    assert after == (before or 0) + 1


def test_voice_turn_records_stt_tts_llm_latency(tmp_path):
    """A stub voice turn observes all three latency histograms."""
    import asyncio

    from receptionist.adapters import StubLlm, StubStt, StubTts
    from receptionist.config import ClinicConfig, Doctor
    from receptionist.db import Store
    from receptionist.voice_pipeline import VoicePipeline

    store = Store(tmp_path / "voice-metrics.db")
    clinic = ClinicConfig(
        name="Test Clinic", phone="+91 90000 00000", address="1 Test Road",
        hours="Mon-Sat", consultation_fee="Rs. 500",
        doctors=[Doctor(name="Dr. Ananya Rao", specialty="General")],
        services=[], slot_minutes=30, work_start="09:00",
        work_end="19:00", working_days=[0, 1, 2, 3, 4, 5])
    pipeline = VoicePipeline.for_call(
        clinic, store, StubLlm(), StubStt(), StubTts(),
        caller_phone="9876543210")
    pipeline.start()
    asyncio.run(pipeline.handle_audio(b"book an appointment"))
    text = generate_latest().decode()
    for name in ("stt_latency_seconds_count",
                 "tts_latency_seconds_count",
                 "llm_latency_seconds_count"):
        match = re.search(r"^" + name + r" ([0-9.]+)$", text, re.MULTILINE)
        assert match is not None, f"{name} missing from /metrics"
        assert float(match.group(1)) >= 1


def test_metrics_carry_no_phone_numbers(tmp_path):
    client, headers = _client(tmp_path)
    slot = next_working_day()
    client.post("/api/appointments", json={
        "patient_name": "Riya Sharma", "phone": "9876543210",
        "doctor": "Dr. Ananya Rao", "reason": "Fever",
        "start": slot.isoformat(),
    }, headers=headers)
    text = _metrics_text(client)
    assert "9876543210" not in text
    assert "Riya" not in text


# -- Sentry ------------------------------------------------------------------

def test_sentry_disabled_without_dsn():
    assert init_sentry(None) is False
    assert init_sentry("") is False


def test_sentry_init_called_with_dsn(monkeypatch):
    calls = {}

    import sentry_sdk

    def _fake_init(**kwargs):
        calls.update(kwargs)

    monkeypatch.setattr(sentry_sdk, "init", _fake_init)
    assert init_sentry("https://public@o0.ingest.sentry.io/0",
                       "test") is True
    assert calls["environment"] == "test"
    assert calls["send_default_pii"] is False
    assert callable(calls["before_send"])


def test_sentry_scrub_masks_phone_everywhere():
    event = {
        "message": "call from 9876543210 failed",
        "exception": {"values": [{"value": "timeout for 919876543210"}]},
        "breadcrumbs": {"values": [
            {"message": "dialled 9876543210", "data": {"n": "9876543210"}}]},
        "extra": {"phone": "9876543210", "note": "called 9876543210 twice"},
        "request": {"url": "https://x/plivo/answer", "method": "POST",
                    "data": {"From": "9876543210"},
                    "headers": {"Authorization": "Bearer abc"}},
        "user": {"id": "7", "email": "owner@clinic.in"},
    }
    scrubbed = scrub_event(event)
    assert "9876543210" not in str(scrubbed)
    assert "919876543210" not in str(scrubbed)
    assert "******3210" in scrubbed["message"]
    assert scrubbed["request"] == {"url": "https://x/plivo/answer",
                                   "method": "POST"}
    assert scrubbed["user"] == {"id": "7"}
    assert scrubbed["extra"]["phone"] == "[redacted]"
