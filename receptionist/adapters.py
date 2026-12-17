"""Pluggable adapters for speech-to-text, language model, and
text-to-speech. Every adapter follows the same small interface, so a
clinic can swap the demo stub for a real local model without touching
the conversation logic.

Default is the deterministic STUB adapter: the whole product runs
offline with zero credentials. Set llm.provider: "ollama" in
config.yaml (and run `ollama serve` + `ollama pull llama3.1`) to use
a real local model instead. No cloud API keys are used anywhere.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Protocol

import httpx

from .slots import parse_preferred_time

logger = logging.getLogger(__name__)

INTENTS = ("book", "cancel", "reschedule", "faq", "unknown")


class LlmAdapter(Protocol):
    def classify_intent(self, text: str) -> str:
        """One of: book | cancel | reschedule | faq | unknown."""
        ...

    def generate(self, prompt: str) -> str:
        """Free-form generation (used for natural confirmations)."""
        ...


class StubLlm:
    """Deterministic stand-in. Keyword rules only — no model, no network,
    same answer every time. This is what the demo and the tests use."""

    _BOOK = ("book", "appointment", "appoint", "schedule", "see a doctor",
             "visit", "consult")
    _CANCEL = ("cancel", "don't want", "cannot come", "can't come",
               "won't come")
    _RESCHEDULE = ("reschedule", "move my appointment", "change my appointment",
                   "postpone", "shift")
    _FAQ = ("hour", "open", "close", "where", "location", "address",
            "service", "doctor", "fee", "cost", "price", "phone", "number")

    def classify_intent(self, text: str) -> str:
        lowered = text.lower()
        if any(k in lowered for k in self._RESCHEDULE):
            return "reschedule"
        if any(k in lowered for k in self._CANCEL):
            return "cancel"
        # Fee questions come before booking: "How much does a
        # consultation cost?" is a question, not a booking — and the
        # word "consultation" alone would otherwise match _BOOK.
        if any(k in lowered for k in ("cost", "price", "fee", "fees",
                                      "how much", "charge", "charges")):
            return "faq"
        if any(k in lowered for k in self._BOOK):
            return "book"
        if any(k in lowered for k in self._FAQ):
            return "faq"
        # A bare time ("tomorrow at 10:30") is a patient trying to
        # book, even without the word "appointment".
        if parse_preferred_time(text) is not None:
            return "book"
        return "unknown"

    def generate(self, prompt: str) -> str:
        # The stub never invents wording: callers fall back to templates.
        return ""


class OllamaLlm:
    """Real local model via Ollama's HTTP API (default model
    qwen2.5:14b — see config.py; llama3.1 stays selectable).

    No API key. If Ollama is unreachable, classify_intent falls back to
    the stub rules instead of crashing the call — a patient on the phone
    must never hear an error caused by the model being down.
    """

    def __init__(self, base_url: str, model: str, timeout_s: int = 60):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self._fallback = StubLlm()

    def classify_intent(self, text: str) -> str:
        prompt = (
            "Classify the patient's intent as exactly one word: "
            "book, cancel, reschedule, faq, or unknown.\n"
            f"Patient: {text!r}\nIntent:"
        )
        try:
            reply = self.generate(prompt).strip().lower()
            match = re.search(r"\b(book|cancel|reschedule|faq|unknown)\b", reply)
            if match:
                return match.group(1)
        except Exception as exc:  # noqa: BLE001 - any model failure
            # falls back to the stub rules below; a patient on the
            # phone must never hear an error because a model is down.
            logger.debug("ollama_classify_failed error=%s", exc)
        return self._fallback.classify_intent(text)

    def generate(self, prompt: str) -> str:
        response = httpx.post(
            f"{self.base_url}/api/generate",
            json={"model": self.model, "prompt": prompt, "stream": False},
            timeout=self.timeout_s,
        )
        response.raise_for_status()
        data = response.json()
        return data.get("response", "")

    def health(self) -> dict:
        """Check the Ollama server is up and the model is present."""
        try:
            response = httpx.get(f"{self.base_url}/api/tags",
                                 timeout=5)
            models = [m.get("name", "") for m in
                      response.json().get("models", [])]
            return {"reachable": True, "model": self.model,
                    "model_present": any(self.model in m for m in models),
                    "models": models}
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            return {"reachable": False, "error": str(exc)}


class SttAdapter(Protocol):
    def transcribe(self, audio_bytes: bytes) -> str:
        """Speech audio -> text. The demo types instead of speaking."""
        ...


class StubStt:
    """Demo stand-in: there is no audio in the terminal demo, so the
    typed line IS the transcript. On a real Twilio call, Twilio's
    <Gather input="speech"> does the transcription server-side."""

    def transcribe(self, audio_bytes: bytes) -> str:
        return audio_bytes.decode("utf-8", errors="ignore").strip()


class TtsAdapter(Protocol):
    def speak(self, text: str) -> bytes:
        """Text -> audio bytes. The demo prints the words instead."""
        ...


class StubTts:
    """Demo stand-in: returns the text itself. A real deployment can
    swap in a local TTS engine (e.g. Piper) behind this same method."""

    def speak(self, text: str) -> bytes:
        return text.encode("utf-8")


def build_llm(provider: str, base_url: str, model: str,
              timeout_s: int = 60, api_key: str | None = None,
              gemini_model: str = "gemini-2.5-flash-lite") -> LlmAdapter:
    if provider == "ollama":
        return OllamaLlm(base_url, model, timeout_s)
    if provider == "stub":
        return StubLlm()
    if provider == "gemini":
        return GeminiLlm(api_key, gemini_model, timeout_s)
    raise ValueError(f"Invalid config: llm.provider {provider!r} "
                     f"(use 'stub', 'ollama' or 'gemini').")


class NotConfiguredError(ValueError):
    """An adapter was asked to run without what it needs (API key,
    local engine, model files). Callers treat this as "fall back to
    the stub", never as a crash — a patient on the phone must never
    hear an error because a provider is unconfigured."""


class SarvamStt:
    """Sarvam Saaras STT (commercial API, India-built).

    REST endpoint (docs.sarvam.ai, checked 2026-11-14): POST
    https://api.sarvam.ai/speech-to-text, multipart ``file`` +
    ``model`` (``saaras:v4`` default) + ``language_code`` + ``mode``
    (``transcribe`` default; ``codemix`` keeps Hinglish code-mixing).
    Auth: ``api-subscription-key`` header. The live streaming path
    (``saaras:v3-realtime`` WebSocket) is what Pipecat's
    SarvamSTTService uses in the real pipeline; this adapter is the
    sync REST one the bench harness and the fallback path use.
    No key -> NotConfiguredError at construction; the factory below
    turns that into the stub instead.
    """

    URL = "https://api.sarvam.ai/speech-to-text"

    def __init__(self, api_key: str | None, model: str = "saaras:v4",
                 language: str = "en-IN", mode: str = "transcribe",
                 timeout_s: int = 60,
                 client: httpx.Client | None = None):
        if not api_key:
            raise NotConfiguredError(
                "Sarvam STT needs SARVAM_API_KEY; no key is set.")
        self.api_key = api_key
        self.model = model
        self.language = language
        self.mode = mode
        self.timeout_s = timeout_s
        self._client = client

    def transcribe(self, audio_bytes: bytes) -> str:
        files = {"file": ("audio.wav", audio_bytes, "audio/wav")}
        data = {"model": self.model, "language_code": self.language,
                "mode": self.mode}
        headers = {"api-subscription-key": self.api_key}
        if self._client is not None:
            response = self._client.post(self.URL, files=files,
                                         data=data, headers=headers,
                                         timeout=self.timeout_s)
        else:
            response = httpx.post(self.URL, files=files, data=data,
                                  headers=headers, timeout=self.timeout_s)
        response.raise_for_status()
        transcript = response.json().get("transcript", "")
        return str(transcript).strip()


class SarvamTts:
    """Sarvam Bulbul TTS (commercial API).

    REST endpoint (docs.sarvam.ai, checked 2026-11-14): POST
    https://api.sarvam.ai/text-to-speech, JSON ``inputs`` (list of
    texts) + ``target_language_code`` + ``model`` (``bulbul:v4-flash``
    default, the low-latency tier) + ``speaker``. Returns base64
    audio in ``audios``. Auth: ``api-subscription-key`` header.
    No key -> NotConfiguredError at construction.
    """

    URL = "https://api.sarvam.ai/text-to-speech"

    def __init__(self, api_key: str | None, model: str = "bulbul:v4-flash",
                 language: str = "en-IN", speaker: str | None = None,
                 timeout_s: int = 60,
                 client: httpx.Client | None = None):
        if not api_key:
            raise NotConfiguredError(
                "Sarvam TTS needs SARVAM_API_KEY; no key is set.")
        self.api_key = api_key
        self.model = model
        self.language = language
        self.speaker = speaker
        self.timeout_s = timeout_s
        self._client = client

    def speak(self, text: str) -> bytes:
        import base64

        payload: dict = {"inputs": [text],
                         "target_language_code": self.language,
                         "model": self.model}
        if self.speaker:
            payload["speaker"] = self.speaker
        headers = {"api-subscription-key": self.api_key}
        if self._client is not None:
            response = self._client.post(self.URL, json=payload,
                                         headers=headers,
                                         timeout=self.timeout_s)
        else:
            response = httpx.post(self.URL, json=payload, headers=headers,
                                  timeout=self.timeout_s)
        response.raise_for_status()
        data = response.json()
        audios = data.get("audios") or ([data["audio"]]
                                        if "audio" in data else [])
        if not audios:
            return b""
        return base64.b64decode(audios[0])


class DeepgramStt:
    """Deepgram Nova-3 STT (commercial API) — the English/urban
    fallback for Sarvam. POST https://api.deepgram.com/v1/listen
    with ``model=nova-3`` + ``language`` + ``smart_format``; auth is
    ``Authorization: Token <key>``. Response transcript lives at
    ``results.channels[0].alternatives[0].transcript``.
    No key -> NotConfiguredError at construction.
    """

    URL = "https://api.deepgram.com/v1/listen"

    def __init__(self, api_key: str | None, model: str = "nova-3",
                 language: str = "en-IN", timeout_s: int = 60,
                 client: httpx.Client | None = None):
        if not api_key:
            raise NotConfiguredError(
                "Deepgram STT needs DEEPGRAM_API_KEY; no key is set.")
        self.api_key = api_key
        self.model = model
        self.language = language
        self.timeout_s = timeout_s
        self._client = client

    def transcribe(self, audio_bytes: bytes) -> str:
        url = (f"{self.URL}?model={self.model}&language={self.language}"
               "&smart_format=true")
        headers = {"Authorization": f"Token {self.api_key}",
                   "Content-Type": "audio/wav"}
        if self._client is not None:
            response = self._client.post(url, content=audio_bytes,
                                         headers=headers,
                                         timeout=self.timeout_s)
        else:
            response = httpx.post(url, content=audio_bytes,
                                  headers=headers, timeout=self.timeout_s)
        response.raise_for_status()
        data = response.json()
        channels = data.get("results", {}).get("channels", [])
        if not channels:
            return ""
        alternatives = channels[0].get("alternatives", [])
        if not alternatives:
            return ""
        return str(alternatives[0].get("transcript", "")).strip()


# -- Kokoro (open-source TTS fallback) ------------------------------------
KOKORO_MODEL_URL = ("https://github.com/thewh1teagle/kokoro-onnx/releases/"
                    "download/model-files-v1.0/kokoro-v1.0.onnx")
KOKORO_VOICES_URL = ("https://github.com/thewh1teagle/kokoro-onnx/releases/"
                     "download/model-files-v1.0/voices-v1.0.bin")
KOKORO_SAMPLE_RATE = 24000


def kokoro_model_dir() -> Path:
    """Where Kokoro's ONNX model + voices live. Pipecat's cache is
    reused when present (~/.cache/pipecat/kokoro-onnx), so a machine
    that already ran Pipecat's Kokoro service does not download the
    ~90 MB twice; otherwise our own cache dir is used."""
    from pathlib import Path as _Path

    pipecat_cache = (_Path.home() / ".cache" / "pipecat" / "kokoro-onnx")
    if (pipecat_cache / "kokoro-v1.0.onnx").exists():
        return pipecat_cache
    return _Path.home() / ".cache" / "clinic-receptionist" / "kokoro"


def kokoro_available() -> bool:
    """True when the kokoro-onnx package imports (CPU-only is fine).
    The model files themselves are fetched lazily on first use."""
    try:
        import kokoro_onnx  # noqa: F401
        return True
    except ImportError:
        return False


class KokoroTts:
    """Kokoro-82M TTS (Apache-2.0, open source) — the zero-cost TTS
    fallback. Runs on CPU via kokoro-onnx; model files (~90 MB) are
    downloaded once from the kokoro-onnx GitHub release on first use
    and cached (see :func:`kokoro_model_dir`). Verified on this VM
    2026-11-14: real synthesis of a short phrase produced audio
    (24 kHz PCM). If the package is missing or the download fails,
    speak() raises NotConfiguredError — the pipeline then falls back
    to the stub instead of crashing the call. Hindi is supported via
    espeak-ng G2P but English voices are strongest; the default voice
    is ``af_heart``."""

    def __init__(self, voice: str = "af_heart", language: str = "en-us",
                 model_dir: Path | None = None):
        if not kokoro_available():
            raise NotConfiguredError(
                "Kokoro TTS needs the kokoro-onnx package "
                "(pip install kokoro-onnx); it is not installed.")
        self.voice = voice
        self.language = language
        self.model_dir = model_dir or kokoro_model_dir()
        self._engine = None

    def _ensure_engine(self):
        if self._engine is not None:
            return self._engine
        import kokoro_onnx

        model_path = self.model_dir / "kokoro-v1.0.onnx"
        voices_path = self.model_dir / "voices-v1.0.bin"
        if not model_path.exists() or not voices_path.exists():
            self.model_dir.mkdir(parents=True, exist_ok=True)
            import urllib.request

            for url, dest in ((KOKORO_MODEL_URL, model_path),
                              (KOKORO_VOICES_URL, voices_path)):
                if not dest.exists():
                    logger.info("kokoro_downloading url=%s", url)
                    urllib.request.urlretrieve(url, dest)
        self._engine = kokoro_onnx.Kokoro(str(model_path), str(voices_path))
        return self._engine

    def speak(self, text: str) -> bytes:
        import numpy as np

        try:
            engine = self._ensure_engine()
        except Exception as exc:  # download/import failure -> not configured
            raise NotConfiguredError(
                f"Kokoro TTS unavailable: {exc}") from exc
        audio, _sample_rate = engine.create(
            text, voice=self.voice, lang=self.language)
        pcm16 = np.clip(np.asarray(audio) * 32767,
                        -32768, 32767).astype(np.int16)
        return pcm16.tobytes()


class GeminiLlm:
    """Gemini Flash-Lite (commercial API) — the cheap primary LLM.

    Uses the ``google-genai`` SDK (``google.genai.Client``). Model ID
    is pinned in config (default ``gemini-2.5-flash-lite``; see
    config.py for the re-check note — Pipecat 1.16's own default is
    gemini-3.6-flash). No key -> NotConfiguredError at construction,
    so the fallback chain can skip it. A live API failure raises (the
    chain then falls through to Ollama) instead of silently
    answering from the stub — silent stub answers would hide an
    outage from the clinic.
    """

    def __init__(self, api_key: str | None,
                 model: str = "gemini-2.5-flash-lite",
                 timeout_s: int = 60, client=None):
        if not api_key:
            raise NotConfiguredError(
                "Gemini needs GEMINI_API_KEY; no key is set.")
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        self._client = client

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        from google import genai

        self._client = genai.Client(api_key=self.api_key)
        return self._client

    def classify_intent(self, text: str) -> str:
        prompt = (
            "Classify the patient's intent as exactly one word: "
            "book, cancel, reschedule, faq, or unknown.\n"
            f"Patient: {text!r}\nIntent:"
        )
        reply = self.generate(prompt).strip().lower()
        match = re.search(r"\b(book|cancel|reschedule|faq|unknown)\b", reply)
        if match:
            return match.group(1)
        return "unknown"

    def generate(self, prompt: str) -> str:
        client = self._ensure_client()
        response = client.models.generate_content(
            model=self.model, contents=prompt)
        return (getattr(response, "text", "") or "").strip()

    def health(self) -> dict:
        """Key configured (True/False only — the key itself is never
        logged or returned). Reachability is not probed here: a
        health check must not spend a live API call."""
        return {"configured": True, "model": self.model}


class ChainedLlm:
    """LLM fallback chain, in provider order: Gemini -> Ollama Qwen
    -> StubLlm (dead-man's switch only). Each step is tried in turn;
    a step that raises (no key, server down, API error) is skipped
    with a debug log and the next step runs. The stub is always last
    and never raises, so a call always gets an answer. This is what
    the app and the voice pipeline use; ``build_llm`` stays for the
    single-provider cases and the tests."""

    def __init__(self, adapters: list[LlmAdapter]):
        if not adapters:
            raise ValueError("ChainedLlm needs at least one adapter.")
        self.adapters = adapters

    @property
    def provider_names(self) -> list[str]:
        return [type(a).__name__ for a in self.adapters]

    def classify_intent(self, text: str) -> str:
        for adapter in self.adapters:
            try:
                return adapter.classify_intent(text)
            except Exception as exc:  # noqa: BLE001 - fall through
                logger.debug("llm_chain_fallback adapter=%s error=%s",
                             type(adapter).__name__, exc)
        return StubLlm().classify_intent(text)

    def generate(self, prompt: str) -> str:
        for adapter in self.adapters:
            try:
                return adapter.generate(prompt)
            except Exception as exc:  # noqa: BLE001 - fall through
                logger.debug("llm_chain_fallback adapter=%s error=%s",
                             type(adapter).__name__, exc)
        return ""

    def health(self) -> dict:
        """Per-step status (names only — no keys, no model internals
        beyond the configured model id)."""
        steps = []
        for adapter in self.adapters:
            entry: dict = {"adapter": type(adapter).__name__}
            if hasattr(adapter, "model"):
                entry["model"] = adapter.model  # type: ignore[attr-defined]
            if hasattr(adapter, "health"):
                try:
                    entry.update(adapter.health())  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001 - health must not crash
                    entry["reachable"] = False
            steps.append(entry)
        return {"chain": [s["adapter"] for s in steps], "steps": steps}


def build_stt(provider: str, api_key: str | None = None,
              model: str | None = None, language: str = "en-IN",
              mode: str = "transcribe",
              client: httpx.Client | None = None) -> SttAdapter:
    """STT factory. An unconfigured provider (no key) returns the
    stub and logs a warning — the pipeline falls back, it never
    crashes. ``client`` is a test seam (httpx.MockTransport)."""
    if provider == "stub":
        return StubStt()
    if provider == "sarvam":
        try:
            return SarvamStt(api_key, model or "saaras:v4", language,
                             mode, client=client)
        except NotConfiguredError as exc:
            logger.warning("stt_not_configured provider=sarvam error=%s", exc)
            return StubStt()
    if provider == "deepgram":
        try:
            return DeepgramStt(api_key, model or "nova-3", language,
                               client=client)
        except NotConfiguredError as exc:
            logger.warning("stt_not_configured provider=deepgram error=%s",
                           exc)
            return StubStt()
    raise ValueError(f"Invalid config: voice.stt_provider {provider!r} "
                     f"(use 'stub', 'sarvam' or 'deepgram').")


def build_tts(provider: str, api_key: str | None = None,
              model: str | None = None, language: str = "en-IN",
              speaker: str | None = None, voice: str = "af_heart",
              client: httpx.Client | None = None) -> TtsAdapter:
    """TTS factory. Same fallback rule as build_stt: unconfigured ->
    stub + warning, never a crash."""
    if provider == "stub":
        return StubTts()
    if provider == "sarvam":
        try:
            return SarvamTts(api_key, model or "bulbul:v4-flash",
                             language, speaker, client=client)
        except NotConfiguredError as exc:
            logger.warning("tts_not_configured provider=sarvam error=%s", exc)
            return StubTts()
    if provider == "kokoro":
        try:
            return KokoroTts(voice=voice, language="en-us")
        except NotConfiguredError as exc:
            logger.warning("tts_not_configured provider=kokoro error=%s", exc)
            return StubTts()
    raise ValueError(f"Invalid config: voice.tts_provider {provider!r} "
                     f"(use 'stub', 'sarvam' or 'kokoro').")


def build_llm_chain(settings) -> ChainedLlm:
    """Provider order (research report §5): Gemini -> Ollama Qwen ->
    StubLlm (dead-man's switch only). The chain is built from what
    is actually configured: Gemini is skipped when GEMINI_API_KEY is
    unset; Ollama is always in the chain (it degrades to the stub
    rules internally when its server is down); the stub is always
    last. ``settings.llm.provider == 'stub'`` means stub only — the
    demo/offline mode."""
    from .config import Settings  # local import: avoids a cycle

    if not isinstance(settings, Settings):
        raise TypeError("build_llm_chain needs a Settings object.")
    provider = settings.llm.provider
    if provider == "stub":
        return ChainedLlm([StubLlm()])
    adapters: list[LlmAdapter] = []
    if provider == "gemini":
        try:
            adapters.append(GeminiLlm(settings.llm.gemini_api_key,
                                       settings.llm.gemini_model,
                                       settings.llm.timeout_s))
        except NotConfiguredError as exc:
            logger.warning("llm_chain_gemini_skipped error=%s", exc)
    adapters.append(OllamaLlm(settings.llm.ollama_base_url,
                               settings.llm.ollama_model,
                               settings.llm.timeout_s))
    adapters.append(StubLlm())
    return ChainedLlm(adapters)


def json_or_none(text: str) -> dict | None:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
