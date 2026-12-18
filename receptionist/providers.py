"""Provider registry: every external capability as a config slot.

Architecture v2 §4. Each slot (LLM, STT, TTS, telephony, messaging,
payments) reports: the selected provider, its kind
(stub | local | hosted | api | none), whether it is configured, the
names of env vars still missing, and the fallback chain. Booleans and
env *names* only — secret values never appear in any report.

The registry is the contract Ashish fills in later: hosted models he
runs himself (OpenAI-compatible endpoints), or provider APIs. Until a
slot is configured the product degrades honestly (stub / not
configured) instead of pretending to be live.
"""

from __future__ import annotations

from .config import Settings

_KINDS = {
    "llm": {"stub": "stub", "ollama": "local", "gemini": "api",
            "hosted": "hosted"},
    "stt": {"stub": "stub", "sarvam": "api", "deepgram": "api",
            "hosted": "hosted"},
    "tts": {"stub": "stub", "sarvam": "api", "kokoro": "local",
            "hosted": "hosted"},
}


def _slot(selected: str, kind: str, missing: list[str],
          chain: list[str]) -> dict:
    chain = list(dict.fromkeys(chain))
    return {
        "selected": selected,
        "kind": kind,
        "configured": not missing,
        "missing_env": missing,
        "fallback_chain": chain,
    }


def _llm_slot(settings: Settings) -> dict:
    provider = settings.llm.provider
    missing: list[str] = []
    if provider == "gemini" and not settings.llm.gemini_api_key:
        missing = ["GEMINI_API_KEY"]
    elif provider == "hosted":
        if not settings.llm.hosted_base_url:
            missing.append("HOSTED_LLM_BASE_URL")
        if not settings.llm.hosted_model:
            missing.append("HOSTED_LLM_MODEL")
    # ollama needs no key (local server); stub needs nothing.
    chain = ([provider] if provider != "stub" else []) + [s for s in ("gemini", "ollama")
                          if s != provider] + ["stub"]
    return _slot(provider, _KINDS["llm"].get(provider, "none"),
                 missing, chain)


def _stt_slot(settings: Settings) -> dict:
    provider = settings.voice.stt_provider
    missing: list[str] = []
    if provider == "sarvam" and not settings.voice.sarvam_api_key:
        missing = ["SARVAM_API_KEY"]
    elif provider == "deepgram" and not settings.voice.deepgram_api_key:
        missing = ["DEEPGRAM_API_KEY"]
    elif provider == "hosted":
        if not settings.voice.hosted_stt_base_url:
            missing.append("HOSTED_STT_BASE_URL")
        if not settings.voice.hosted_stt_model:
            missing.append("HOSTED_STT_MODEL")
    chain = ([provider] if provider != "stub" else []) + [s for s in ("sarvam", "deepgram")
                          if s != provider] + ["stub"]
    return _slot(provider, _KINDS["stt"].get(provider, "none"),
                 missing, chain)


def _tts_slot(settings: Settings) -> dict:
    provider = settings.voice.tts_provider
    missing: list[str] = []
    if provider == "sarvam" and not settings.voice.sarvam_api_key:
        missing = ["SARVAM_API_KEY"]
    elif provider == "hosted":
        if not settings.voice.hosted_tts_base_url:
            missing.append("HOSTED_TTS_BASE_URL")
        if not settings.voice.hosted_tts_model:
            missing.append("HOSTED_TTS_MODEL")
    # kokoro is local/open-source; stub needs nothing.
    chain = ([provider] if provider != "stub" else []) + [s for s in ("sarvam", "kokoro")
                          if s != provider] + ["stub"]
    return _slot(provider, _KINDS["tts"].get(provider, "none"),
                 missing, chain)


def _telephony_slot(settings: Settings) -> dict:
    missing = []
    if not settings.plivo.auth_token:
        missing.append("PLIVO_AUTH_TOKEN")
    if not settings.twilio.auth_token:
        missing.append("TWILIO_AUTH_TOKEN")
    configured = not missing or bool(
        settings.plivo.auth_token or settings.twilio.auth_token)
    selected = ("plivo" if settings.plivo.auth_token else
                "twilio" if settings.twilio.auth_token else "none")
    slot = _slot(selected, "api" if selected != "none" else "none",
                 [] if configured else missing,
                 ["plivo", "twilio"])
    slot["configured"] = configured
    return slot


def _messaging_slot(settings: Settings) -> dict:
    missing = []
    if not settings.whatsapp.access_token:
        missing.append("WHATSAPP_ACCESS_TOKEN")
    if not settings.whatsapp.phone_number_id:
        missing.append("WHATSAPP_PHONE_NUMBER_ID")
    return _slot("whatsapp" if not missing else "none",
                 "api" if not missing else "none",
                 missing, ["whatsapp", "sms"])


def _payments_slot(settings: Settings) -> dict:
    razorpay = bool(settings.billing.key_id
                    and settings.billing.key_secret)
    stripe = bool(settings.stripe.secret_key)
    missing = []
    if not razorpay:
        missing += ["RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET"]
    if not stripe:
        missing.append("STRIPE_SECRET_KEY")
    configured = razorpay or stripe
    selected = ("razorpay" if razorpay else
                "stripe" if stripe else "none")
    slot = _slot(selected, "api" if configured else "none",
                 [] if configured else missing,
                 ["razorpay", "stripe"])
    slot["configured"] = configured
    # Honesty: Stripe is readiness-only today (no charge path).
    slot["stripe_mode"] = "readiness_only" if stripe else "not_configured"
    return slot


def provider_readiness(settings: Settings) -> dict:
    """Full slot report. ``demo_ready`` = the zero-config demo runs;
    ``live_ready`` additionally needs telephony + a real voice stack
    + payments configured — and even then the compliance gates in
    docs/architecture-v2.md §9 decide, not this function."""
    slots = {
        "llm": _llm_slot(settings),
        "stt": _stt_slot(settings),
        "tts": _tts_slot(settings),
        "telephony": _telephony_slot(settings),
        "messaging": _messaging_slot(settings),
        "payments": _payments_slot(settings),
    }
    demo_ready = all(slots[name]["configured"]
                     for name in ("llm", "stt", "tts"))
    live_ready = bool(
        demo_ready
        and slots["telephony"]["configured"]
        and slots["payments"]["configured"]
        and slots["llm"]["kind"] in ("api", "hosted", "local")
        and slots["stt"]["kind"] in ("api", "hosted")
        and slots["tts"]["kind"] in ("api", "hosted", "local"))
    return {"slots": slots, "demo_ready": demo_ready,
            "live_ready": live_ready}
