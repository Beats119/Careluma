"""Step 2: config tests — the new voice/plivo/mcp sections, the
Qwen 14B default, env overrides for the new keys, and startup
validation of the new provider fields."""

from __future__ import annotations

import pytest

from receptionist.config import Settings


def test_step2_defaults():
    settings = Settings()
    # LLM: shipped default is the stub (zero keys -> demo still
    # works); Gemini is the primary when llm.provider is "gemini"
    # (config.yaml) and Ollama Qwen 14B is the fallback (llama3.1
    # still selectable via config/env — it is no longer the default).
    assert settings.llm.provider == "stub"
    assert settings.llm.gemini_model == "gemini-2.5-flash-lite"
    assert settings.llm.ollama_model == "qwen2.5:14b"
    assert settings.llm.gemini_api_key is None
    # Voice: stubs by default (zero keys -> demo still works).
    assert settings.voice.stt_provider == "stub"
    assert settings.voice.tts_provider == "stub"
    assert settings.voice.sarvam_stt_model == "saaras:v4"
    assert settings.voice.sarvam_tts_model == "bulbul:v4-flash"
    assert settings.voice.deepgram_model == "nova-3"
    assert settings.voice.kokoro_voice == "af_heart"
    assert settings.voice.sarvam_api_key is None
    assert settings.voice.deepgram_api_key is None
    # Plivo: signature verification on by default; no creds by default.
    assert settings.plivo.verify_signature is True
    assert settings.plivo.auth_token is None
    assert settings.plivo.auth_id is None
    assert settings.plivo.stream_url is None
    # MCP server on by default (loopback only).
    assert settings.mcp.enabled is True
    assert settings.mcp.host == "127.0.0.1"
    assert settings.mcp.port == 8001


def test_step2_env_overrides(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1")
    monkeypatch.setenv("STT_PROVIDER", "sarvam")
    monkeypatch.setenv("TTS_PROVIDER", "kokoro")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-key")
    monkeypatch.setenv("DEEPGRAM_API_KEY", "deepgram-key")
    monkeypatch.setenv("SARVAM_STT_MODEL", "saaras:v3-realtime")
    monkeypatch.setenv("KOKORO_VOICE", "af_sky")
    monkeypatch.setenv("PLIVO_AUTH_TOKEN", "plivo-token")
    monkeypatch.setenv("PLIVO_AUTH_ID", "plivo-id")
    monkeypatch.setenv("PLIVO_STREAM_URL", "wss://example.com/stream")
    monkeypatch.setenv("MCP_PORT", "8002")
    # Env overrides live in Settings.load() (config.yaml + env), not
    # in the bare Settings() dataclass.
    settings = Settings.load()
    assert settings.llm.provider == "gemini"
    assert settings.llm.gemini_api_key == "gemini-key"
    assert settings.llm.ollama_model == "llama3.1"  # still selectable
    assert settings.voice.stt_provider == "sarvam"
    assert settings.voice.tts_provider == "kokoro"
    assert settings.voice.sarvam_api_key == "sarvam-key"
    assert settings.voice.deepgram_api_key == "deepgram-key"
    assert settings.voice.sarvam_stt_model == "saaras:v3-realtime"
    assert settings.voice.kokoro_voice == "af_sky"
    assert settings.plivo.auth_token == "plivo-token"
    assert settings.plivo.auth_id == "plivo-id"
    assert settings.plivo.stream_url == "wss://example.com/stream"
    assert settings.mcp.port == 8002


def test_validate_for_startup_accepts_gemini_and_rejects_bad_voice():
    settings = Settings()
    settings.llm.provider = "gemini"
    settings.validate_for_startup()  # no key needed to validate
    settings.voice.stt_provider = "whisper"
    with pytest.raises(ValueError, match="stt_provider"):
        settings.validate_for_startup()
    settings.voice.stt_provider = "stub"
    settings.voice.tts_provider = "piper"
    with pytest.raises(ValueError, match="tts_provider"):
        settings.validate_for_startup()


def test_validate_for_startup_rejects_bad_llm_provider():
    settings = Settings()
    settings.llm.provider = "claude"
    with pytest.raises(ValueError, match="llm.provider"):
        settings.validate_for_startup()
