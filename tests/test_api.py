"""HTTP layer: dashboard, JSON API, Twilio webhooks."""

from __future__ import annotations

from receptionist.config import Settings
from tests.conftest import authed_client, next_working_day


def _client(tmp_path, monkeypatch):
    settings = Settings()
    settings.database.path = str(tmp_path / "api.db")
    client, headers, _app = authed_client(settings)
    return client, settings, headers


def test_health(tmp_path, monkeypatch):
    client, _, _ = _client(tmp_path, monkeypatch)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["llm_provider"] == "stub"


def test_dashboard_lists_appointments(tmp_path, monkeypatch):
    client, _, headers = _client(tmp_path, monkeypatch)
    slot = next_working_day()
    client.post("/api/appointments", json={
        "patient_name": "Riya Sharma", "phone": "9876543210",
        "doctor": "Dr. Ananya Rao", "reason": "Fever",
        "start": slot.isoformat(),
    }, headers=headers)
    page = client.get("/", headers=headers)
    assert page.status_code == 200
    assert "Riya Sharma" in page.text
    assert "Dr. Ananya Rao" in page.text


def test_create_appointment_api(tmp_path, monkeypatch):
    client, _, headers = _client(tmp_path, monkeypatch)
    slot = next_working_day()
    response = client.post("/api/appointments", json={
        "patient_name": "Riya Sharma", "phone": "9876543210",
        "doctor": "Dr. Ananya Rao", "reason": "Fever",
        "start": slot.isoformat(),
    }, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "booked"


def test_create_conflicting_appointment_returns_409(tmp_path, monkeypatch):
    client, _, headers = _client(tmp_path, monkeypatch)
    slot = next_working_day()
    body = {"patient_name": "Riya Sharma", "phone": "9876543210",
            "doctor": "Dr. Ananya Rao", "reason": "Fever",
            "start": slot.isoformat()}
    assert client.post("/api/appointments", json=body,
                       headers=headers).status_code == 200
    conflict = client.post("/api/appointments", json=body, headers=headers)
    assert conflict.status_code == 409


def test_voice_webhook_returns_twiml(tmp_path, monkeypatch):
    client, _, _ = _client(tmp_path, monkeypatch)
    first = client.post("/voice", data={"CallSid": "CA123",
                                        "From": "+919876543210"})
    assert first.status_code == 200
    assert "<Gather" in first.text
    assert "AI receptionist" in first.text

    second = client.post("/voice", data={
        "CallSid": "CA123", "SpeechResult": "I want to book an appointment"})
    assert second.status_code == 200
    assert "full name" in second.text.lower()


def test_voice_status_callback(tmp_path, monkeypatch):
    client, _, headers = _client(tmp_path, monkeypatch)
    client.post("/voice", data={"CallSid": "CA999", "From": "+919876543210"})
    response = client.post("/voice/status", data={
        "CallSid": "CA999", "CallStatus": "completed"})
    assert response.status_code == 200
    assert response.json()["ok"] is True
    # The interrupted call was still logged.
    assert len(client.get("/api/calls", headers=headers).json()) == 1
