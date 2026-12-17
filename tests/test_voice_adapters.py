"""Step 2: STT/TTS/LLM adapter tests. Live providers are verified
with fakes only — httpx.MockTransport for the REST adapters, a fake
genai client for Gemini, a dead Ollama port for the local fallback.
No real API key exists and none is used here."""

from __future__ import annotations

import base64

import httpx
import pytest

from receptionist.adapters import (
    ChainedLlm,
    DeepgramStt,
    GeminiLlm,
    KokoroTts,
    NotConfiguredError,
    OllamaLlm,
    SarvamStt,
    SarvamTts,
    StubLlm,
    StubStt,
    StubTts,
    build_llm,
    build_llm_chain,
    build_stt,
    build_tts,
    kokoro_available,
)
from receptionist.config import Settings


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# -- Sarvam STT ---------------------------------------------------------------

def test_sarvam_stt_transcribes_mock_response():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/speech-to-text"
        assert request.headers["api-subscription-key"] == "fake-key"
        assert "saaras:v4" in request.content.decode("utf-8", "ignore")
        return httpx.Response(200, json={"transcript": "  book appointment  "})

    stt = SarvamStt("fake-key", client=_mock_client(handler))
    assert stt.transcribe(b"fake-audio") == "book appointment"


def test_sarvam_stt_api_error_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "bad key"})

    stt = SarvamStt("fake-key", client=_mock_client(handler))
    with pytest.raises(httpx.HTTPStatusError):
        stt.transcribe(b"fake-audio")


def test_sarvam_stt_no_key_is_not_configured():
    with pytest.raises(NotConfiguredError):
        SarvamStt(None)
    assert isinstance(build_stt("sarvam", api_key=None), StubStt)


# -- Sarvam TTS ---------------------------------------------------------------

def test_sarvam_tts_returns_decoded_audio():
    audio = b"\x00\x01\x02\x03" * 10

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/text-to-speech"
        payload = request.read()
        assert b"bulbul:v4-flash" in payload
        return httpx.Response(200, json={
            "audios": [base64.b64encode(audio).decode()]})

    tts = SarvamTts("fake-key", client=_mock_client(handler))
    assert tts.speak("Hello") == audio


def test_sarvam_tts_no_key_is_not_configured():
    with pytest.raises(NotConfiguredError):
        SarvamTts(None)
    assert isinstance(build_tts("sarvam", api_key=None), StubTts)


# -- Deepgram STT --------------------------------------------------------------

def test_deepgram_stt_transcribes_mock_response():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        assert "model=nova-3" in str(request.url)
        return httpx.Response(200, json={
            "results": {"channels": [{"alternatives": [
                {"transcript": "reschedule my appointment"}]}]}})

    stt = DeepgramStt("fake-key", client=_mock_client(handler))
    assert stt.transcribe(b"fake-audio") == "reschedule my appointment"
    assert seen["auth"] == "Token fake-key"


def test_deepgram_stt_empty_transcript():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "results": {"channels": [{"alternatives": [{"transcript": ""}]}]}})

    stt = DeepgramStt("fake-key", client=_mock_client(handler))
    assert stt.transcribe(b"fake-audio") == ""


def test_deepgram_stt_no_key_is_not_configured():
    with pytest.raises(NotConfiguredError):
        DeepgramStt(None)
    assert isinstance(build_stt("deepgram", api_key=None), StubStt)


# -- Kokoro TTS -----------------------------------------------------------------

def test_kokoro_available_and_synthesizes_real_audio():
    if not kokoro_available():
        pytest.skip("kokoro-onnx not installed on this VM")
    tts = KokoroTts()
    audio = tts.speak("Hello, this is a test.")
    # 24 kHz 16-bit PCM: a short phrase is thousands of samples.
    assert len(audio) > 1000
    assert len(audio) % 2 == 0
    assert isinstance(build_tts("kokoro"), KokoroTts)


def test_kokoro_missing_package_falls_back_to_stub(monkeypatch):
    monkeypatch.setattr("receptionist.adapters.kokoro_available",
                        lambda: False)
    with pytest.raises(NotConfiguredError):
        KokoroTts()
    assert isinstance(build_tts("kokoro"), StubTts)


# -- factories -------------------------------------------------------------------

def test_build_stt_tts_invalid_provider_raises():
    with pytest.raises(ValueError):
        build_stt("whisper")
    with pytest.raises(ValueError):
        build_tts("piper")


# -- Gemini LLM -------------------------------------------------------------------

class _FakeGenaiClient:
    """Fake google-genai client: generate_content returns canned text."""

    def __init__(self, text: str = "book", fail: bool = False):
        self._text = text
        self._fail = fail
        self.models = self

    def generate_content(self, model, contents):
        if self._fail:
            raise RuntimeError("gemini unavailable")
        self.last_model = model
        self.last_contents = contents
        return type("Resp", (), {"text": self._text})()


def test_gemini_classifies_with_fake_client():
    llm = GeminiLlm("fake-key", client=_FakeGenaiClient("The intent is book."))
    assert llm.classify_intent("I want an appointment") == "book"
    assert llm.generate("hello") == "The intent is book."


def test_gemini_no_key_is_not_configured():
    with pytest.raises(NotConfiguredError):
        GeminiLlm(None)
    with pytest.raises(ValueError):
        build_llm("gemini", "http://localhost:11434", "qwen2.5:14b",
                  api_key=None)


def test_gemini_api_failure_raises_so_chain_can_fall_through():
    llm = GeminiLlm("fake-key", client=_FakeGenaiClient(fail=True))
    with pytest.raises(RuntimeError):
        llm.generate("hello")


def test_gemini_health_reports_configured_not_key():
    llm = GeminiLlm("fake-key")
    health = llm.health()
    assert health["configured"] is True
    assert "fake-key" not in str(health)


# -- Ollama + chain ---------------------------------------------------------------

def test_ollama_unreachable_falls_back_to_stub_rules():
    llm = OllamaLlm("http://127.0.0.1:1", "qwen2.5:14b", timeout_s=2)
    assert llm.classify_intent("I would like to book an appointment") == "book"
    assert llm.classify_intent("please cancel it") == "cancel"


class _FailingLlm:
    def classify_intent(self, text: str) -> str:
        raise RuntimeError("model down")

    def generate(self, prompt: str) -> str:
        raise RuntimeError("model down")


def test_chain_gemini_first_then_stub():
    chain = ChainedLlm([GeminiLlm("fake-key", client=_FakeGenaiClient("cancel")),
                        _FailingLlm(), StubLlm()])
    assert chain.classify_intent("anything") == "cancel"
    assert chain.provider_names == ["GeminiLlm", "_FailingLlm", "StubLlm"]


def test_chain_falls_through_to_stub_when_everything_fails():
    chain = ChainedLlm([_FailingLlm(), StubLlm()])
    assert chain.classify_intent("I would like to book") == "book"
    assert chain.generate("anything") == ""


def test_build_llm_chain_order_and_defaults(monkeypatch):
    settings = Settings()
    assert settings.llm.ollama_model == "qwen2.5:14b"
    assert settings.llm.gemini_model == "gemini-2.5-flash-lite"
    # Default provider is gemini, no key set -> Gemini skipped,
    # Ollama Qwen then stub.
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings.llm.provider = "gemini"
    settings.llm.gemini_api_key = None
    chain = build_llm_chain(settings)
    assert chain.provider_names == ["OllamaLlm", "StubLlm"]
    assert chain.adapters[0].model == "qwen2.5:14b"
    # Stub-only mode (demo/offline) has exactly one adapter.
    settings.llm.provider = "stub"
    assert build_llm_chain(settings).provider_names == ["StubLlm"]
    # Ollama mode: no Gemini step at all.
    settings.llm.provider = "ollama"
    assert build_llm_chain(settings).provider_names == [
        "OllamaLlm", "StubLlm"]


def test_build_llm_gemini_needs_key():
    with pytest.raises(NotConfiguredError):
        build_llm("gemini", "http://localhost:11434", "qwen2.5:14b")
    llm = build_llm("gemini", "http://localhost:11434", "qwen2.5:14b",
                    api_key="fake-key")
    assert isinstance(llm, GeminiLlm)
    assert llm.model == "gemini-2.5-flash-lite"
