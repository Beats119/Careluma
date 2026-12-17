"""API hardening: every endpoint must reject malformed input with a
clear 4xx, never a 500 or a silently accepted bad booking.

Written FIRST (TDD) — these failed against the v0.1 API, which
accepted unknown doctors, past times, closed days and out-of-hours
bookings, and had no validation on names or phone numbers.
"""

from __future__ import annotations

from datetime import timedelta

from receptionist.config import Settings
from tests.conftest import authed_client, next_sunday, next_working_day


def _client(tmp_path):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, _, _ = authed_client(settings)
    return client


def _body(slot, **overrides):
    body = {
        "patient_name": "Riya Sharma",
        "phone": "9876543210",
        "doctor": "Dr. Ananya Rao",
        "reason": "Fever",
        "start": slot.isoformat(),
    }
    body.update(overrides)
    return body


# -- malformed bodies -------------------------------------------------

def test_missing_required_field_is_422(tmp_path):
    client = _client(tmp_path)
    body = _body(next_working_day())
    del body["phone"]
    assert client.post("/api/appointments", json=body).status_code == 422


def test_malformed_json_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post(
        "/api/appointments", content="{not json",
        headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_garbage_start_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(), start="yesterday"))
    assert response.status_code == 422


def test_wrong_type_start_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(), start={"day": 1}))
    assert response.status_code == 422


def test_empty_patient_name_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(), patient_name="   "))
    assert response.status_code == 422


def test_short_phone_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(), phone="123"))
    assert response.status_code == 422


def test_phone_with_letters_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(), phone="98765abcde"))
    assert response.status_code == 422


def test_empty_doctor_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(), doctor="  "))
    assert response.status_code == 422


# -- business-rule validation -----------------------------------------

def test_unknown_doctor_is_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(),
                                      doctor="Dr. Nobody"))
    assert response.status_code == 422
    assert "doctor" in response.text.lower()


def test_past_booking_is_422(tmp_path):
    client = _client(tmp_path)
    past = next_working_day(days_ahead=1) - timedelta(days=30)
    response = client.post("/api/appointments", json=_body(past))
    assert response.status_code == 422
    assert "past" in response.text.lower()


def test_closed_day_booking_is_422(tmp_path):
    client = _client(tmp_path)
    sunday = next_sunday()
    response = client.post("/api/appointments", json=_body(sunday))
    assert response.status_code == 422
    assert "closed" in response.text.lower()


def test_outside_hours_booking_is_422(tmp_path):
    client = _client(tmp_path)
    slot = next_working_day().replace(hour=20, minute=30)
    response = client.post("/api/appointments", json=_body(slot))
    assert response.status_code == 422
    slot = next_working_day().replace(hour=7, minute=0)
    response = client.post("/api/appointments", json=_body(slot))
    assert response.status_code == 422


def test_booking_at_closing_edge_is_422(tmp_path):
    # 19:00 start with a 30-min slot ends after closing (19:30 > 19:00).
    client = _client(tmp_path)
    slot = next_working_day().replace(hour=19, minute=0)
    response = client.post("/api/appointments", json=_body(slot))
    assert response.status_code == 422


def test_booking_last_valid_slot_is_ok(tmp_path):
    # 18:30 + 30 min ends exactly at 19:00 closing — allowed.
    client = _client(tmp_path)
    slot = next_working_day().replace(hour=18, minute=30)
    response = client.post("/api/appointments", json=_body(slot))
    assert response.status_code == 200


def test_phone_with_spaces_and_plus_is_accepted(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/appointments",
                           json=_body(next_working_day(),
                                      phone="+91 98765 43210"))
    assert response.status_code == 200
    assert response.json()["phone"] == "919876543210"


# -- query params and webhooks -----------------------------------------

def test_bad_status_filter_is_422(tmp_path):
    client = _client(tmp_path)
    assert client.get("/api/appointments?status=bogus").status_code == 422
    assert client.get("/api/appointments?status=booked").status_code == 200


def test_voice_webhook_without_callsid_still_works(tmp_path):
    client = _client(tmp_path)
    response = client.post("/voice", data={})
    assert response.status_code == 200
    assert "<Gather" in response.text


def test_voice_webhook_empty_speech_result(tmp_path):
    client = _client(tmp_path)
    client.post("/voice", data={"CallSid": "CA1", "From": "+919876543210"})
    response = client.post("/voice", data={"CallSid": "CA1", "SpeechResult": ""})
    assert response.status_code == 200
    assert "didn" in response.text.lower()  # "didn't catch that" (HTML-escaped)


def test_voice_status_without_fields(tmp_path):
    client = _client(tmp_path)
    response = client.post("/voice/status", data={})
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_dashboard_shows_degraded_warning(tmp_path):
    # Point the database at a directory: Store falls back to memory
    # and the dashboard must say so loudly.
    settings = Settings()
    settings.database.path = str(tmp_path)  # a directory, not a file
    client, _, _ = authed_client(settings)
    page = client.get("/")
    assert page.status_code == 200
    assert "not being saved" in page.text.lower() or "degraded" in page.text.lower()
