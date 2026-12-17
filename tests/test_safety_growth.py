"""V2 trust + growth layer: safety, ROI, digest, readiness, demo.

These tests are the contract for the overnight upgrade. They are
deterministic and offline: no telephony, payment, WhatsApp or LLM
provider is contacted.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from receptionist.config import Settings
from receptionist.demo import main as demo_main
from receptionist.growth import (
    build_owner_digest,
    build_readiness,
    calculate_roi,
    demo_scenarios,
    missed_call_priority,
    no_show_risk,
    recall_segments,
)
from receptionist.safety import classify_safety, redact_pii, redact_transcript
from tests.conftest import authed_client, next_working_day

KOLKATA = ZoneInfo("Asia/Kolkata")


def _client(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, headers, app = authed_client(settings)
    return client, headers, app, settings


# -- safety classification --------------------------------------------

@pytest.mark.parametrize("text", [
    "My father has chest pain and cannot breathe",
    "Patient is unconscious after a fall",
    "There is severe bleeding and it will not stop",
    "I feel like I want to kill myself",
    "She is having a seizure right now",
])
def test_emergency_symptoms_are_escalated(text):
    decision = classify_safety(text)
    assert decision is not None
    assert decision.kind == "emergency"
    assert decision.signals


@pytest.mark.parametrize("text", [
    "Which antibiotic should I take for tooth pain?",
    "Can you diagnose why my gums are bleeding?",
    "What dosage of paracetamol should my child take?",
    "Please prescribe something for fever",
])
def test_medical_advice_requests_are_bounded(text):
    decision = classify_safety(text)
    assert decision is not None
    assert decision.kind == "medical_advice"


@pytest.mark.parametrize("text", [
    "I want to talk to a human",
    "Please connect me to the doctor",
    "Can the receptionist call me back?",
])
def test_human_handoff_intent_is_detected(text):
    decision = classify_safety(text)
    assert decision is not None
    assert decision.kind == "human_handoff"


def test_normal_booking_language_is_not_blocked():
    assert classify_safety("I want to book a dental checkup tomorrow") is None
    assert classify_safety("My tooth hurts, I need an appointment") is None


def test_redact_pii_masks_phone_email_and_otp():
    text = "Call +91 98765 43210, mail riya@example.com, OTP is 123456"
    redacted = redact_pii(text)
    assert "98765" not in redacted
    assert "riya@example.com" not in redacted
    assert "123456" not in redacted
    assert "3210" in redacted
    assert "[email redacted]" in redacted
    assert "[code redacted]" in redacted


def test_redact_transcript_does_not_mutate_original():
    transcript = [{"speaker": "patient", "text": "My number is 9876543210"}]
    redacted = redact_transcript(transcript)
    assert "9876543210" not in redacted[0]["text"]
    assert transcript[0]["text"] == "My number is 9876543210"


# -- conversation integration ------------------------------------------

def test_conversation_emergency_stops_booking(receptionist, store):
    receptionist.start()
    assert "full name" in receptionist.handle(
        "I want to book an appointment").lower()
    reply = receptionist.handle("Actually my father has chest pain")
    assert receptionist.state == "DONE"
    assert receptionist.outcome == "emergency_escalated"
    assert "108" in reply or "emergency" in reply.lower()
    assert store.list_appointments() == []


def test_conversation_medical_advice_refuses_then_can_book(receptionist):
    receptionist.start()
    reply = receptionist.handle("Which antibiotic should I take?")
    assert receptionist.outcome == "medical_advice_refused"
    assert "cannot" in reply.lower() or "can't" in reply.lower()
    assert "book" in reply.lower()
    # The patient can still choose the safe path: booking.
    assert "full name" in receptionist.handle(
        "I want to book an appointment").lower()


def test_conversation_human_handoff(receptionist):
    receptionist.start()
    reply = receptionist.handle("Please connect me to a human")
    assert receptionist.state == "DONE"
    assert receptionist.outcome == "human_handoff"
    assert "human" in reply.lower() or "team" in reply.lower()


def test_conversation_transcript_redacts_patient_pii(receptionist):
    receptionist.start()
    receptionist.handle("I want to book an appointment")
    receptionist.handle("Riya Sharma")
    receptionist.handle("9876543210")
    joined = " ".join(t["text"] for t in receptionist.transcript)
    assert "9876543210" not in joined
    assert receptionist.phone == "9876543210"


# -- growth engine ------------------------------------------------------

def test_roi_calculator_recovers_missed_call_revenue():
    roi = calculate_roi(
        missed_calls_per_day=6,
        booking_conversion_rate=0.35,
        average_value_inr=1200,
        working_days_per_month=26,
        monthly_fee_inr=5000,
        setup_fee_inr=15000,
    )
    assert roi["recovered_bookings_per_month"] == pytest.approx(54.6)
    assert roi["recovered_revenue_inr"] == pytest.approx(65520)
    assert roi["net_gain_inr"] == pytest.approx(60520)
    assert roi["first_month_net_gain_inr"] == pytest.approx(45520)
    assert roi["break_even_bookings_per_month"] == 5
    assert roi["payback_days"] == 8
    assert roi["roi_multiple"] > 10


def test_roi_calculator_validates_inputs():
    with pytest.raises(ValueError):
        calculate_roi(missed_calls_per_day=-1)
    with pytest.raises(ValueError):
        calculate_roi(booking_conversion_rate=1.5)
    with pytest.raises(ValueError):
        calculate_roi(average_value_inr=0)


def test_missed_call_priority_is_explainable():
    now = datetime(2026, 12, 17, 21, 30, tzinfo=KOLKATA)
    scored = missed_call_priority({
        "caller_phone": "9876543210",
        "outcome": "human_handoff",
        "created_at": now.isoformat(),
        "transcript": [{"speaker": "patient", "text": "severe tooth pain"}],
        "attempts": 2,
    }, now=now)
    assert scored["score"] >= 70
    assert scored["level"] in ("high", "urgent")
    assert scored["reasons"]
    assert "9876543210" not in json.dumps(scored)


def test_no_show_risk_is_explainable():
    now = datetime(2026, 12, 17, 9, 0, tzinfo=KOLKATA)
    scored = no_show_risk({
        "patient_name": "Riya Sharma",
        "phone": "9876543210",
        "start": (now + timedelta(days=10)).isoformat(),
        "reminder_sent": False,
        "past_no_shows": 2,
        "past_cancellations": 1,
        "is_first_visit": True,
    }, now=now)
    assert scored["score"] >= 60
    assert scored["level"] in ("high", "medium")
    assert any("reminder" in r.lower() for r in scored["reasons"])


def test_recall_segments_find_due_lapsed_and_follow_up():
    now = datetime(2026, 12, 17, 9, 0, tzinfo=KOLKATA)
    appointments = [
        {"patient_name": "Due Patient", "phone": "9000000001",
         "reason": "Cleaning", "status": "booked",
         "start": (now - timedelta(days=180)).isoformat()},
        {"patient_name": "Lapsed Patient", "phone": "9000000002",
         "reason": "Checkup", "status": "booked",
         "start": (now - timedelta(days=400)).isoformat()},
        {"patient_name": "Follow Patient", "phone": "9000000003",
         "reason": "Root canal", "status": "booked",
         "start": (now - timedelta(days=5)).isoformat()},
        {"patient_name": "Future Patient", "phone": "9000000004",
         "reason": "Checkup", "status": "booked",
         "start": (now + timedelta(days=2)).isoformat()},
    ]
    segments = recall_segments(appointments, now=now)
    assert segments["due_checkup"][0]["patient_name"] == "Due Patient"
    assert segments["lapsed_patient"][0]["patient_name"] == "Lapsed Patient"
    assert segments["post_treatment_follow_up"][0]["patient_name"] == "Follow Patient"
    assert "9000000001" not in json.dumps(segments)


def test_owner_digest_summarises_today_and_actions(clinic):
    now = datetime(2026, 12, 17, 21, 0, tzinfo=KOLKATA)
    appointments = [
        {"id": 1, "patient_name": "Riya", "phone": "9876543210",
         "doctor": clinic.doctors[0].name, "reason": "Cleaning",
         "status": "booked", "reminder_sent": False,
         "start": now.replace(hour=10).isoformat()},
        {"id": 2, "patient_name": "Arjun", "phone": "9000000001",
         "doctor": clinic.doctors[0].name, "reason": "Checkup",
         "status": "cancelled", "reminder_sent": True,
         "start": now.replace(hour=11).isoformat()},
    ]
    calls = [
        {"caller_phone": "9876543210", "outcome": "booked",
         "created_at": now.replace(hour=20, minute=30).isoformat(),
         "transcript": []},
        {"caller_phone": "9000000002", "outcome": "human_handoff",
         "created_at": now.replace(hour=20, minute=45).isoformat(),
         "transcript": [{"speaker": "patient", "text": "human please"}]},
    ]
    digest = build_owner_digest(
        appointments, calls, clinic=clinic, now=now,
        average_value_inr=1200)
    assert digest["bookings_today"] == 1
    assert digest["cancellations_today"] == 1
    assert digest["calls_today"] == 2
    assert digest["after_hours_saves"] >= 1
    assert digest["estimated_revenue_protected_inr"] == 1200
    assert digest["top_actions"]
    assert "9876543210" not in json.dumps(digest)


def test_readiness_reports_demo_vs_live_without_secrets():
    settings = Settings()
    settings.plivo.auth_token = "super-secret-token"
    readiness = build_readiness(
        settings, database_backend="sqlite", database_degraded=False,
        voice_stt="stub", voice_tts="stub", llm_chain=["stub"])
    keys = {c["key"]: c for c in readiness["checks"]}
    assert keys["safety_guardrails"]["status"] == "ready"
    assert keys["telephony"]["status"] in ("ready", "demo", "blocked")
    assert readiness["demo_ready"] is True
    assert readiness["live_ready"] is False
    assert "super-secret-token" not in json.dumps(readiness)


def test_demo_scenarios_cover_sales_proof_points():
    scenarios = demo_scenarios()
    ids = {s["id"] for s in scenarios}
    assert {
        "dental_after_hours_booking",
        "emergency_escalation",
        "medical_advice_boundary",
        "human_handoff",
        "missed_call_roi",
        "no_double_booking",
    } <= ids
    assert all(s["expected_outcome"] and s["proof_points"] for s in scenarios)


# -- API endpoints -------------------------------------------------------

def test_growth_roi_endpoint_validates_and_calculates(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    response = client.get(
        "/api/growth/roi",
        params={
            "missed_calls_per_day": 6,
            "booking_conversion_rate": 0.35,
            "average_value_inr": 1200,
            "working_days_per_month": 26,
            "monthly_fee_inr": 5000,
            "setup_fee_inr": 15000,
        }, headers=headers)
    assert response.status_code == 200
    assert response.json()["recovered_revenue_inr"] == pytest.approx(65520)
    bad = client.get("/api/growth/roi",
                     params={"booking_conversion_rate": 2}, headers=headers)
    assert bad.status_code == 422


def test_owner_digest_readiness_and_demo_endpoints(tmp_path):
    client, headers, _app, _settings = _client(tmp_path)
    slot = next_working_day()
    client.post("/api/appointments", json={
        "patient_name": "Riya Sharma", "phone": "9876543210",
        "doctor": "Dr. Ananya Rao", "reason": "Cleaning",
        "start": slot.isoformat(),
    }, headers=headers)

    digest = client.get("/api/growth/owner-digest", headers=headers)
    assert digest.status_code == 200
    assert "top_actions" in digest.json()
    assert "9876543210" not in digest.text

    readiness = client.get("/api/readiness", headers=headers)
    assert readiness.status_code == 200
    assert readiness.json()["demo_ready"] is True
    assert readiness.json()["live_ready"] is False

    scenarios = client.get("/api/demo/scenarios", headers=headers)
    assert scenarios.status_code == 200
    assert scenarios.json()["scenarios"]


def test_growth_endpoints_require_auth(tmp_path):
    client, _headers, _app, _settings = _client(tmp_path)
    client.headers.pop("Authorization", None)
    assert client.get("/api/growth/roi").status_code == 401
    assert client.get("/api/growth/owner-digest").status_code == 401
    assert client.get("/api/readiness").status_code == 401
    assert client.get("/api/demo/scenarios").status_code == 401


# -- demo CLI -------------------------------------------------------------

def test_demo_growth_cli_prints_roi_safety_and_digest(
        tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"""
clinic:
  name: "Test Dental Clinic"
  phone: "+91 90000 00000"
  doctors:
    - name: "Dr. Ananya Rao"
      specialty: "Dentist"
  timezone: "Asia/Kolkata"
llm:
  provider: "stub"
database:
  path: "{tmp_path / 'demo.db'}"
""")
    monkeypatch.setattr(sys, "argv", ["demo", "--config", str(cfg), "--growth"])
    demo_main()
    out = capsys.readouterr().out
    assert "Missed-call ROI" in out
    assert "Emergency escalation" in out
    assert "Owner digest" in out
    assert "14-day pilot" in out
