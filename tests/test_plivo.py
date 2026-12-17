"""Step 2: Plivo telephony tests — signature, tenant routing, XML,
media stream. No real Plivo account, number or call is involved:
signatures are computed with a test token, audio is mock mu-law.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from pipecat.audio.g711 import pcm_to_ulaw
from starlette.websockets import WebSocketDisconnect

from receptionist.app import create_app
from receptionist.config import Settings
from receptionist.plivo import (
    numbers_match,
    plivo_answer_xml,
    resolve_tenant,
    sign_v3,
    verify_plivo_signature,
)

TOKEN = "test-plivo-auth-token"
URL = "http://testserver/plivo/answer"
NONCE = "test-nonce-123"
PARAMS = {"CallUUID": "call-1", "From": "+919876543210",
          "To": "+919000000000"}


def _sig(params=None, nonce=NONCE, token=TOKEN, url=URL):
    return sign_v3(token, url, params or PARAMS, nonce)


def _headers(signature=None, nonce=NONCE, ma=False):
    # Lowercase keys: verify_plivo_signature reads Starlette's
    # case-insensitive headers, so production keys are normalised.
    headers = {"x-plivo-signature-v3-nonce": nonce}
    if ma:
        headers["x-plivo-signature-ma-v3"] = signature
    else:
        headers["x-plivo-signature-v3"] = signature
    return headers


# -- signature (V3) ---------------------------------------------------------

def test_sign_v3_matches_hand_computed_hmac():
    canonical = URL + "".join(f"{k}{PARAMS[k]}" for k in sorted(PARAMS)) + NONCE
    expected = base64.b64encode(hmac.new(
        TOKEN.encode(), canonical.encode(), hashlib.sha256).digest()).decode()
    assert _sig() == expected


def test_verify_accepts_v3_and_ma_v3():
    headers = _headers(_sig())
    assert verify_plivo_signature(TOKEN, URL, PARAMS, headers) is True
    headers = _headers(_sig(), ma=True)
    assert verify_plivo_signature(TOKEN, URL, PARAMS, headers) is True


def test_verify_rejects_forged_signature():
    headers = _headers("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    assert verify_plivo_signature(TOKEN, URL, PARAMS, headers) is False


def test_verify_rejects_tampered_params():
    tampered = dict(PARAMS, From="+911111111111")
    headers = _headers(_sig())
    assert verify_plivo_signature(TOKEN, URL, tampered, headers) is False


def test_verify_rejects_missing_nonce_and_headers():
    assert verify_plivo_signature(TOKEN, URL, PARAMS, {}) is False
    headers = {"X-Plivo-Signature-V3": _sig()}
    assert verify_plivo_signature(TOKEN, URL, PARAMS, headers) is False


def test_verify_accepts_anything_without_a_token():
    # No token configured (dev/demo mode): nothing to verify against.
    assert verify_plivo_signature(None, URL, PARAMS, {}) is True


def test_numbers_match_normalises_indian_numbers():
    assert numbers_match("+919876543210", "919876543210") is True
    assert numbers_match("9876543210", "+919876543210") is True
    assert numbers_match("+919876543210", "+919876543211") is False
    assert numbers_match(None, "+919876543210") is False
    assert numbers_match("", "") is False


def test_plivo_answer_xml_escapes_greeting():
    xml = plivo_answer_xml("Hello <Riya> & welcome",
                           "wss://example.com/plivo/stream")
    assert "&lt;Riya&gt;" in xml
    assert "&amp;" in xml
    assert "<Stream" in xml
    assert 'contentType="audio/x-l16;rate=8000"' in xml


# -- HTTP webhooks ------------------------------------------------------------

def _app(tmp_path, token=None):
    settings = Settings()
    settings.database.path = str(tmp_path / "plivo.db")
    if token is not None:
        settings.plivo.auth_token = token
    return create_app(settings)


def _answer(client, token=None, **overrides):
    params = dict(PARAMS, **overrides)
    headers = {}
    if token is not None:
        headers = _headers(_sig(params))
    return client.post("/plivo/answer", data=params, headers=headers)


def test_plivo_answer_happy_path(tmp_path):
    client = TestClient(_app(tmp_path))
    response = _answer(client)
    assert response.status_code == 200
    assert "<Response>" in response.text
    assert "<Speak>" in response.text
    assert "<Stream" in response.text
    assert "ws://testserver/plivo/stream" in response.text


def test_plivo_answer_rejects_forged_signature(tmp_path):
    client = TestClient(_app(tmp_path, token=TOKEN))
    response = client.post(
        "/plivo/answer", data=PARAMS,
        headers=_headers("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="))
    assert response.status_code == 403


def test_plivo_answer_rejects_missing_signature_when_token_set(tmp_path):
    client = TestClient(_app(tmp_path, token=TOKEN))
    response = client.post("/plivo/answer", data=PARAMS)
    assert response.status_code == 403


def test_plivo_answer_accepts_valid_signature(tmp_path):
    client = TestClient(_app(tmp_path, token=TOKEN))
    response = _answer(client, token=TOKEN)
    assert response.status_code == 200
    assert "<Stream" in response.text


def test_plivo_answer_accepts_ma_signature(tmp_path):
    client = TestClient(_app(tmp_path, token=TOKEN))
    response = client.post(
        "/plivo/answer", data=PARAMS, headers=_headers(_sig(), ma=True))
    assert response.status_code == 200


def test_plivo_hangup_finishes_call(tmp_path):
    app = _app(tmp_path)
    client = TestClient(app)
    assert _answer(client).status_code == 200
    response = client.post("/plivo/hangup", data={"CallUUID": "call-1"})
    assert response.status_code == 200
    assert "<Response" in response.text
    logs = app.state.store.list_call_logs()
    assert len(logs) == 1
    assert logs[0]["outcome"] in ("", "faq_answered")


def test_plivo_hangup_unknown_call_is_noop(tmp_path):
    client = TestClient(_app(tmp_path))
    response = client.post("/plivo/hangup", data={"CallUUID": "nope"})
    assert response.status_code == 200


def test_plivo_answer_unknown_number_falls_back_to_default(tmp_path, caplog):
    client = TestClient(_app(tmp_path))
    response = _answer(client, To="+919999999999")
    assert response.status_code == 200
    assert "Test Clinic" in response.text or "Sunrise" in response.text


def test_plivo_webhook_rate_limit(tmp_path):
    client = TestClient(_app(tmp_path))
    last = None
    for _ in range(31):
        last = client.post("/plivo/answer", data=PARAMS)
    assert last.status_code == 429


# -- tenant resolution on Postgres --------------------------------------------

def test_resolve_tenant_by_plivo_number_pg():
    from receptionist.config import ClinicConfig, Doctor
    from receptionist.pgstore import PostgresStore
    from tests.conftest import (
        pg_drop_db,
        pg_fresh_db,
        pg_server_available,
    )

    if not pg_server_available():
        pytest.skip("no Postgres server at TEST_DATABASE_URL")
    url = pg_fresh_db("test_step2_plivo_tenant")
    try:
        store = PostgresStore(url)
        store.ensure_schema()
        clinic_a = store.seed_default_clinic(Settings())
        other = ClinicConfig(
            name="Second Clinic", phone="+91 91111 11111",
            doctors=[Doctor(name="Dr. Vikram Shah",
                            specialty="Pediatrician")])
        clinic_b = store.create_clinic(other)
        with store.engine.begin() as conn:
            from sqlalchemy import text
            conn.execute(text(
                "UPDATE clinics SET plivo_number = :n WHERE id = :id"),
                {"n": "+919876500001", "id": clinic_b.id})
        assert store.get_clinic_by_plivo_number("+919876500001") == clinic_b.id
        assert store.get_clinic_by_plivo_number("9876500001") == clinic_b.id
        assert store.get_clinic_by_plivo_number("+919876500099") is None
        # Unknown number -> default clinic (the seeded one).
        assert resolve_tenant(store, "+919876500099",
                              clinic_a.id) == clinic_a.id
        assert resolve_tenant(store, "+919876500001",
                              clinic_a.id) == clinic_b.id
        store.close()
    finally:
        pg_drop_db("test_step2_plivo_tenant")


# -- media stream (WebSocket) ---------------------------------------------------

def test_plivo_stream_end_to_end(tmp_path):
    """Answer -> media stream -> pipeline replies with playAudio ->
    stop -> call finished and logged. Audio is mock mu-law (the
    phrase round-trips to garbled but decodable text, so the stub
    STT produces a transcript and the pipeline answers)."""
    app = _app(tmp_path)
    client = TestClient(app)
    assert _answer(client).status_code == 200

    phrase = b"I would like to book an appointment " * 4
    payload = base64.b64encode(pcm_to_ulaw(phrase)).decode()
    received: list[str] = []

    def _reader(ws):
        # The socket closing at the end of the test is expected.
        with contextlib.suppress(Exception):
            while True:
                received.append(ws.receive_text())

    with client.websocket_connect("/plivo/stream") as ws:
        thread = threading.Thread(target=_reader, args=(ws,), daemon=True)
        thread.start()
        ws.send_text(json.dumps({
            "event": "start",
            "start": {"streamId": "stream-1", "callId": "call-1"}}))
        # Malformed input must not kill the session: a non-JSON
        # message and a media event with no payload are ignored.
        ws.send_text("this is not json")
        ws.send_text(json.dumps(
            {"event": "media", "media": {"payload": ""}}))
        for _ in range(6):
            ws.send_text(json.dumps({
                "event": "media",
                "media": {"payload": payload}}))
            time.sleep(0.05)
        time.sleep(1.5)  # let the pipeline answer
        ws.send_text(json.dumps({"event": "stop"}))
        time.sleep(1.0)
        ws.close()
        thread.join(timeout=5)

    play_audio = [m for m in received
                  if json.loads(m).get("event") == "playAudio"]
    assert play_audio, f"no playAudio in {received!r}"
    logs = app.state.store.list_call_logs()
    assert len(logs) == 1
    assert logs[0]["caller_phone"] == "+919876543210"


def test_plivo_stream_unknown_call_is_closed(tmp_path):
    app = _app(tmp_path)
    client = TestClient(app)
    with client.websocket_connect("/plivo/stream") as ws:
        ws.send_text(json.dumps({
            "event": "start",
            "start": {"streamId": "stream-9", "callId": "no-such-call"}}))
        time.sleep(0.5)
        # The server closes unknown calls with 4403; a subsequent
        # send/receive must fail rather than hang.
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
