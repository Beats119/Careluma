"""Provider registry + API platform layer (architecture v2).

Contract: every external capability is a config slot (stub / local /
hosted / api); readiness reports booleans and missing env *names*
only — never secret values. Booking creation honours Idempotency-Key;
every response carries X-Request-ID; list endpoints paginate;
liveness/readiness are separate.
"""

from __future__ import annotations

import json

from receptionist.config import Settings
from receptionist.providers import provider_readiness
from tests.conftest import authed_client, next_working_day


def _client(tmp_path, settings=None):
    settings = settings or Settings()
    settings.database.path = str(tmp_path / "api.db")
    return authed_client(settings)


def _booking_body():
    return {
        "patient_name": "Test Patient",
        "phone": "9876543210",
        "doctor": "Dr. Ananya Rao",
        "reason": "Fever",
        "start": next_working_day().isoformat(),
    }


# -- provider registry -------------------------------------------------------

def test_registry_covers_all_slots_with_kinds():
    report = provider_readiness(Settings())
    slots = report["slots"]
    assert set(slots) == {"llm", "stt", "tts", "telephony",
                          "messaging", "payments"}
    for slot in slots.values():
        assert slot["selected"]
        assert slot["kind"] in ("stub", "local", "hosted", "api", "none")
        assert isinstance(slot["configured"], bool)
        assert isinstance(slot["missing_env"], list)
        assert isinstance(slot["fallback_chain"], list)


def test_registry_defaults_are_demo_safe():
    report = provider_readiness(Settings())
    # Zero-config demo: stub LLM/STT/TTS selected and "configured"
    # (they need nothing); telephony/payments honestly not configured.
    assert report["slots"]["llm"]["selected"] == "stub"
    assert report["slots"]["llm"]["configured"] is True
    assert report["slots"]["telephony"]["configured"] is False
    assert "PLIVO_AUTH_TOKEN" in report["slots"]["telephony"]["missing_env"]
    assert report["demo_ready"] is True
    assert report["live_ready"] is False


def test_registry_never_leaks_secret_values():
    settings = Settings()
    settings.llm.provider = "gemini"
    settings.llm.gemini_api_key = "super-secret-value-123"
    settings.voice.stt_provider = "deepgram"
    settings.voice.deepgram_api_key = "dg-secret-456"
    blob = json.dumps(provider_readiness(settings))
    assert "super-secret-value-123" not in blob
    assert "dg-secret-456" not in blob
    report = provider_readiness(settings)
    assert report["slots"]["llm"]["configured"] is True
    assert report["slots"]["stt"]["configured"] is True


def test_registry_hosted_slots():
    settings = Settings()
    settings.llm.provider = "hosted"
    report = provider_readiness(settings)
    assert report["slots"]["llm"]["kind"] == "hosted"
    assert report["slots"]["llm"]["configured"] is False
    assert "HOSTED_LLM_BASE_URL" in report["slots"]["llm"]["missing_env"]
    settings.llm.hosted_base_url = "https://llm.example.internal/v1"
    settings.llm.hosted_model = "qwen2.5-32b-instruct"
    report = provider_readiness(settings)
    assert report["slots"]["llm"]["configured"] is True


def test_registry_fallback_chains_end_at_stub():
    report = provider_readiness(Settings())
    for name in ("llm", "stt", "tts"):
        assert report["slots"][name]["fallback_chain"][-1] == "stub"


def test_providers_endpoint_requires_auth_and_reports(tmp_path):
    client, headers, _app = _client(tmp_path)
    resp = client.get("/api/providers/readiness", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["slots"]["llm"]["selected"] == "stub"
    client.headers.pop("Authorization", None)
    assert client.get("/api/providers/readiness").status_code == 401


# -- platform: request ids, health split, pagination, idempotency -----------

def test_request_id_header_echoed_and_generated(tmp_path):
    client, headers, _app = _client(tmp_path)
    resp = client.get("/health/live", headers=headers)
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id")
    resp = client.get("/health/live",
                      headers={**headers, "X-Request-ID": "test-req-42"})
    assert resp.headers.get("x-request-id") == "test-req-42"


def test_liveness_and_readiness_split(tmp_path):
    client, headers, _app = _client(tmp_path)
    live = client.get("/health/live", headers=headers)
    assert live.status_code == 200 and live.json()["status"] == "ok"
    ready = client.get("/health/ready", headers=headers)
    assert ready.status_code == 200
    assert ready.json()["database"] == "ok"
    # Detailed /health still works and carries the provider summary.
    health = client.get("/health", headers=headers)
    assert health.status_code == 200
    assert health.json()["providers"]["demo_ready"] is True


def test_pagination_limit_offset(tmp_path):
    client, headers, _app = _client(tmp_path)
    from datetime import timedelta

    for i in range(3):
        body = _booking_body()
        body["start"] = (next_working_day()
                         + timedelta(minutes=30 * i)).isoformat()
        assert client.post("/api/appointments", json=body,
                           headers=headers).status_code == 200
    page1 = client.get("/api/appointments?limit=2&offset=0",
                       headers=headers)
    assert page1.status_code == 200 and len(page1.json()) == 2
    page2 = client.get("/api/appointments?limit=2&offset=2",
                       headers=headers)
    assert len(page2.json()) == 1
    ids = {a["id"] for a in page1.json()} | {a["id"] for a in page2.json()}
    assert len(ids) == 3
    # Out-of-range limit is a validation error, not a silent clamp.
    assert client.get("/api/appointments?limit=9999",
                      headers=headers).status_code == 422


def test_idempotency_key_replays_same_booking(tmp_path):
    client, headers, _app = _client(tmp_path)
    body = _booking_body()
    first = client.post("/api/appointments", json=body,
                        headers={**headers, "Idempotency-Key": "k-1"})
    assert first.status_code == 200
    replay = client.post("/api/appointments", json=body,
                         headers={**headers, "Idempotency-Key": "k-1"})
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]
    # Only one appointment exists despite two POSTs.
    listed = client.get("/api/appointments", headers=headers).json()
    assert len(listed) == 1


def test_idempotency_key_reuse_with_different_payload_is_422(tmp_path):
    client, headers, _app = _client(tmp_path)
    body = _booking_body()
    assert client.post("/api/appointments", json=body,
                       headers={**headers,
                                "Idempotency-Key": "k-2"}).status_code == 200
    other = dict(body, patient_name="Someone Else",
                 start=next_working_day(3).isoformat())
    resp = client.post("/api/appointments", json=other,
                       headers={**headers, "Idempotency-Key": "k-2"})
    assert resp.status_code == 422


def test_no_idempotency_key_keeps_existing_behaviour(tmp_path):
    client, headers, _app = _client(tmp_path)
    body = _booking_body()
    assert client.post("/api/appointments", json=body,
                       headers=headers).status_code == 200
    # Same slot again without a key: genuine double-booking -> 409.
    assert client.post("/api/appointments", json=body,
                       headers=headers).status_code == 409
