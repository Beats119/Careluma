"""Adapters: stub behavior, Ollama with a mocked HTTP layer (no real
server), and the SMS senders."""

from __future__ import annotations

import httpx
import pytest

from receptionist.adapters import (
    OllamaLlm,
    StubLlm,
    StubStt,
    StubTts,
    build_llm,
    json_or_none,
)


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=None,
                                        response=self)


def test_stub_llm_intents():
    llm = StubLlm()
    assert llm.classify_intent("I want to book an appointment") == "book"
    assert llm.classify_intent("please cancel my appointment") == "cancel"
    assert llm.classify_intent("can I reschedule to Friday?") == "reschedule"
    assert llm.classify_intent("what are your hours?") == "faq"
    assert llm.classify_intent("blargh wibble") == "unknown"
    assert llm.generate("anything") == ""


def test_stub_stt_and_tts_round_trip():
    assert StubStt().transcribe(b"hello there") == "hello there"
    assert StubTts().speak("hello there") == b"hello there"


def test_build_llm_unknown_provider_names_the_field():
    with pytest.raises(ValueError, match="llm.provider"):
        build_llm("gpt-5", "http://localhost:11434", "llama3.1")


def test_build_llm_stub_and_ollama():
    assert isinstance(build_llm("stub", "", ""), StubLlm)
    assert isinstance(build_llm("ollama", "http://localhost:11434",
                                "llama3.1"), OllamaLlm)


def test_json_or_none():
    assert json_or_none('{"a": 1}') == {"a": 1}
    assert json_or_none("not json") is None
    assert json_or_none(None) is None


def test_ollama_generate_returns_response(monkeypatch):
    seen = {}

    def fake_post(url, json=None, timeout=None):
        seen["url"] = url
        seen["model"] = json["model"]
        return FakeResponse({"response": "hello from the model"})

    monkeypatch.setattr("receptionist.adapters.httpx.post", fake_post)
    llm = OllamaLlm("http://localhost:11434", "llama3.1")
    assert llm.generate("hi") == "hello from the model"
    assert seen["url"] == "http://localhost:11434/api/generate"
    assert seen["model"] == "llama3.1"


def test_ollama_classify_uses_model_reply(monkeypatch):
    monkeypatch.setattr(
        "receptionist.adapters.httpx.post",
        lambda *a, **k: FakeResponse({"response": "The intent is cancel."}))
    assert OllamaLlm("http://localhost:11434", "llama3.1").classify_intent(
        "whatever the patient said") == "cancel"


def test_ollama_classify_falls_back_when_model_is_vague(monkeypatch):
    monkeypatch.setattr(
        "receptionist.adapters.httpx.post",
        lambda *a, **k: FakeResponse({"response": "I am not sure."}))
    llm = OllamaLlm("http://localhost:11434", "llama3.1")
    # Falls back to the stub rules on the original text.
    assert llm.classify_intent("I want to book an appointment") == "book"


def test_ollama_classify_falls_back_when_server_is_down(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("receptionist.adapters.httpx.post", boom)
    llm = OllamaLlm("http://localhost:11434", "llama3.1")
    assert llm.classify_intent("what time do you close?") == "faq"
    assert llm.classify_intent("blargh") == "unknown"


def test_ollama_health_reports_model_present(monkeypatch):
    monkeypatch.setattr(
        "receptionist.adapters.httpx.get",
        lambda *a, **k: FakeResponse(
            {"models": [{"name": "llama3.1:latest"}]}))
    health = OllamaLlm("http://localhost:11434", "llama3.1").health()
    assert health["reachable"] is True
    assert health["model_present"] is True


def test_ollama_health_reports_unreachable(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("receptionist.adapters.httpx.get", boom)
    health = OllamaLlm("http://localhost:11434", "llama3.1").health()
    assert health["reachable"] is False
    assert "connection refused" in health["error"]
