"""Configuration loading: YAML file + environment variable overrides.

No secrets are needed to run the demo. The only external service the
product ever talks to is a local Ollama server (optional), and Twilio
(optional, for a real phone number). Both are off by default.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

from .timeutil import get_tz

_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _parse_hhmm(value: str, field: str) -> tuple[int, int]:
    if not _HHMM_RE.match(value):
        raise ValueError(
            f"{field} {value!r} is not a valid HH:MM time "
            f"(example: '09:00')."
        )
    hour, minute = value.split(":")
    return int(hour), int(minute)


class Doctor(BaseModel):
    name: str
    specialty: str


class ClinicConfig(BaseModel):
    name: str = "Sunrise Family Clinic"
    phone: str = "+91 98765 43210"
    address: str = "12 MG Road, Indiranagar, Bengaluru 560038"
    hours: str = "Monday to Saturday, 9:00 AM to 7:00 PM. Closed on Sundays."
    consultation_fee: str = "Rs. 500 for a general consultation"
    # Defaults describe the sample clinic, so the app runs with zero
    # config; a real clinic replaces them in config.yaml.
    doctors: list[Doctor] = Field(default_factory=lambda: [
        Doctor(name="Dr. Ananya Rao", specialty="General Physician"),
        Doctor(name="Dr. Vikram Shah", specialty="Pediatrician"),
    ])
    services: list[str] = Field(default_factory=list)
    slot_minutes: int = Field(default=30, gt=0)
    work_start: str = "09:00"
    work_end: str = "19:00"
    # Python weekday numbers: 0 = Monday ... 6 = Sunday. Mon-Sat open.
    working_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5])
    # IANA timezone name; all times patients see are in this zone,
    # all times in the database are UTC.
    timezone: str = "Asia/Kolkata"
    # Country code driving emergency number, currency, disclosure
    # and venue wording (see receptionist/locales.py). India default
    # keeps existing behaviour; foreign pilots set US/UK/CA/AU/AE.
    country: str = "IN"
    # AI + recording disclosure at call start. None = locale default
    # (on for foreign locales, on for India too — transparency is
    # never a bad default); set False only with legal sign-off.
    disclosure_enabled: bool | None = None
    # Call-log/transcript retention for this clinic (days). None =
    # the country default (locales.Locale.default_retention_days,
    # 90). Enforced only by the owner-triggered purge
    # (POST /api/retention/purge); nothing auto-deletes.
    retention_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("country")
    @classmethod
    def _validate_country(cls, value: str) -> str:
        from .locales import normalize_country

        try:
            return normalize_country(value)
        except ValueError as exc:
            raise ValueError(f"clinic.country: {exc}") from None

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            get_tz(value)
        except ValueError:
            raise ValueError(
                f"clinic.timezone {value!r} is not a valid IANA "
                f"timezone name (example: 'Asia/Kolkata')."
            ) from None
        return value

    @field_validator("work_start")
    @classmethod
    def _validate_work_start(cls, value: str) -> str:
        _parse_hhmm(value, "clinic.work_start")
        return value

    @field_validator("work_end")
    @classmethod
    def _validate_work_end(cls, value: str, info) -> str:
        _parse_hhmm(value, "clinic.work_end")
        start = info.data.get("work_start")
        if start and _parse_hhmm(value, "clinic.work_end") <= _parse_hhmm(
                start, "clinic.work_start"):
            raise ValueError(
                f"clinic.work_end {value!r} must be after "
                f"clinic.work_start {start!r}."
            )
        return value

    @field_validator("working_days")
    @classmethod
    def _validate_working_days(cls, value: list[int]) -> list[int]:
        bad = [d for d in value if d < 0 or d > 6]
        if bad:
            raise ValueError(
                "clinic.working_days entries must be 0-6 "
                f"(Monday=0 ... Sunday=6), got {bad}."
            )
        return value

    def doctor_names(self) -> list[str]:
        return [d.name for d in self.doctors]

    def find_doctor(self, text: str) -> Doctor | None:
        """Match a doctor by full name or by surname, case-insensitive."""
        lowered = text.lower()
        for doctor in self.doctors:
            if doctor.name.lower() in lowered:
                return doctor
            surname = doctor.name.split()[-1].lower()
            if surname and surname in lowered:
                return doctor
        return None


class LlmConfig(BaseModel):
    provider: str = "stub"  # stub|ollama|gemini|hosted
    ollama_base_url: str = "http://localhost:11434"
    # Qwen 2.5 14B is the configured local fallback (best Hindi/tool-use
    # of the small local models in the research report); llama3.1 stays
    # selectable via config.yaml / OLLAMA_MODEL.
    ollama_model: str = "qwen2.5:14b"
    # Gemini Flash-Lite, the cheap API primary (research report §5).
    # Model IDs move fast: Pipecat 1.16's own default is
    # gemini-3.6-flash, so re-check this ID at deploy time. No live
    # API call is made here to verify it — it only runs with a real
    # GEMINI_API_KEY, which this repo never ships.
    gemini_model: str = "gemini-2.5-flash-lite"
    # API key, environment only (GEMINI_API_KEY). None = not configured;
    # the Gemini adapter then reports "not configured" instead of
    # being constructed. Never put a key in config.yaml or git.
    gemini_api_key: str | None = None
    # Hosted LLM slot: any OpenAI-compatible endpoint Ashish runs or
    # rents (vLLM/TGI on his GPU box, or a hosted inference provider).
    # Env: HOSTED_LLM_BASE_URL / HOSTED_LLM_MODEL / HOSTED_LLM_API_KEY.
    hosted_base_url: str | None = None
    hosted_model: str | None = None
    hosted_api_key: str | None = None
    timeout_s: int = 60


class VoiceConfig(BaseModel):
    """Speech providers. Keys come from the environment only
    (SARVAM_API_KEY, DEEPGRAM_API_KEY) — never from config.yaml.
    When a key is unset the provider reports "not configured" and
    the pipeline falls back to the stub; it never crashes a call."""
    stt_provider: str = "stub"  # stub|sarvam|deepgram|hosted
    tts_provider: str = "stub"  # stub|sarvam|kokoro|hosted
    # Sarvam Saaras v4 is the research-recommended STT (best Hinglish
    # WER on 8 kHz telephony); the 50-call bench in scripts/stt_bench.py
    # is the gate before committing to it (see docs/decisions.md DV-17).
    sarvam_stt_model: str = "saaras:v4"
    sarvam_stt_mode: str = "transcribe"  # transcribe | translate | codemix
    sarvam_language: str = "en-IN"
    # Bulbul V4 Flash is the research-recommended TTS.
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker: str | None = None  # None = Sarvam's default voice
    sarvam_tts_language: str = "en-IN"
    deepgram_model: str = "nova-3"
    deepgram_language: str = "en-IN"
    kokoro_voice: str = "af_heart"
    kokoro_language: str = "en-us"
    # API keys, environment only (SARVAM_API_KEY, DEEPGRAM_API_KEY).
    sarvam_api_key: str | None = None
    deepgram_api_key: str | None = None
    # Hosted STT/TTS slots: OpenAI-compatible speech endpoints Ashish
    # runs or rents (Whisper/Kokoro servers, hosted inference).
    # Env: HOSTED_STT_BASE_URL/MODEL/API_KEY, HOSTED_TTS_* likewise.
    hosted_stt_base_url: str | None = None
    hosted_stt_model: str | None = None
    hosted_stt_api_key: str | None = None
    hosted_tts_base_url: str | None = None
    hosted_tts_model: str | None = None
    hosted_tts_api_key: str | None = None


class PlivoConfig(BaseModel):
    """Plivo telephony. The auth token comes from the environment
    only (PLIVO_AUTH_TOKEN) — never from config.yaml or the DB.
    Per-tenant numbers live on the clinics table (plivo_number);
    the DB stores a *reference* to the credential, never the secret."""
    # Set from PLIVO_AUTH_TOKEN at load time; None = not configured.
    auth_token: str | None = None
    auth_id: str | None = None
    # Verify X-Plivo-Signature-V3 on every webhook while a token is
    # configured. With no token there is nothing to verify against:
    # webhooks are accepted with a loud warning (dev/demo mode only).
    verify_signature: bool = True
    # Public wss:// URL Plivo connects its media stream to, e.g.
    # wss://voice.example.com/plivo/stream (env PLIVO_STREAM_URL).
    # Unset: the answer XML builds one from the request URL (dev only).
    stream_url: str | None = None


class TwilioConfig(BaseModel):
    """Twilio telephony (US/UK fallback path). The auth token comes
    from the environment only (TWILIO_AUTH_TOKEN — the same variable
    the SMS sender reads) and verifies X-Twilio-Signature on the
    /voice webhooks (see receptionist/twilio.py). With no token
    there is nothing to verify against: webhooks are accepted with
    a loud warning (dev/demo mode only), mirroring Plivo."""
    auth_token: str | None = None
    verify_signature: bool = True


class StripeConfig(BaseModel):
    """Stripe payment readiness stub (foreign pilots). Keys come
    from the environment only (STRIPE_SECRET_KEY /
    STRIPE_WEBHOOK_SECRET) and are used for nothing yet: readiness
    reports only whether they are present (booleans), and no code
    path creates a charge, checkout or subscription. Wiring real
    Stripe billing is a later, separately approved step."""
    secret_key: str | None = None
    webhook_secret: str | None = None


class BillingConfig(BaseModel):
    """Razorpay Subscriptions (Step 4). Keys come from the environment
    only (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET /
    RAZORPAY_WEBHOOK_SECRET) — never from config.yaml or the DB.
    When the keys are unset the module reports "not configured" and
    every billing call fails closed; nothing ever fakes a payment.
    ``enforced`` is False by default so the local/demo clinic runs
    ungated; production sets BILLING_ENFORCED=true."""
    key_id: str | None = None
    key_secret: str | None = None
    webhook_secret: str | None = None
    # Razorpay plan id for the ₹5,000/month plan. Unset: the client
    # creates the plan once via the API and the operator records the
    # id (see receptionist/billing.py PLAN_* constants).
    plan_id: str | None = None
    enforced: bool = False


class WhatsAppConfig(BaseModel):
    """Meta WhatsApp Cloud API (Step 4). Credentials come from the
    environment only (WHATSAPP_PHONE_NUMBER_ID /
    WHATSAPP_ACCESS_TOKEN / WHATSAPP_APP_SECRET /
    WHATSAPP_VERIFY_TOKEN) — never from config.yaml or the DB.
    Unset: WhatsApp is "not configured" and reminders fall back to
    SMS; nothing is ever sent through a channel that is not set up."""
    phone_number_id: str | None = None
    access_token: str | None = None
    # Meta App Secret: verifies X-Hub-Signature-256 on the webhook.
    app_secret: str | None = None
    # Token Meta sends back during webhook verification (GET).
    verify_token: str | None = None
    # Template submitted to Meta for approval (see
    # receptionist/whatsapp.py APPOINTMENT_REMINDER_TEMPLATE).
    template_name: str = "appointment_reminder"
    template_language: str = "en"


class ComplianceConfig(BaseModel):
    """DLT / TRAI compliance (Step 5). The sending window binds
    promotional traffic (09:00–21:00 IST); appointment reminders are
    transactional, so enforcement defaults OFF — the correct default
    per the research report §4 — and a clinic can turn it on for a
    conservative policy. The blocklist and template registry are
    always enforced, whatever this flag says."""
    enforce_sending_window: bool = False
    window_start: str = "09:00"
    window_end: str = "21:00"
    window_tz: str = "Asia/Kolkata"


class SentryConfig(BaseModel):
    """Error reporting (Step 5). No DSN means Sentry is disabled
    entirely — the app never crashes for want of it. The DSN comes
    from the environment only (SENTRY_DSN), never from config.yaml."""
    dsn: str | None = None
    environment: str = "development"


class SecurityConfig(BaseModel):
    """HTTP security (Step 5). CORS is same-origin by default: the
    Next.js dashboard talks to FastAPI through its own same-origin
    proxy, so the API needs no cross-origin access in production.
    Dev may add the Next.js dev origin (localhost:3000). Set
    CORS_ORIGINS to a comma-separated list to allow other origins
    explicitly; an empty list means no cross-origin access at all."""
    cors_origins: list[str] = Field(default_factory=lambda: [
        "http://127.0.0.1:3000", "http://localhost:3000"])


class McpConfig(BaseModel):
    """MCP server (Step 2): the clinic tools as an MCP server for
    external LLM clients. Served standalone (see
    receptionist/mcp_server.py), not mounted in the FastAPI app."""
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8001


class ReminderConfig(BaseModel):
    lead_hours: int = 24


class DatabaseConfig(BaseModel):
    path: str = "data/clinic.db"
    # Full SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@host/db.
    # Set via the DATABASE_URL environment variable. When unset, the
    # app uses the SQLite store at ``path`` (demo mode, zero setup).
    url: str | None = None


class PlatformConfig(BaseModel):
    """Scale-out platform slots (architecture v2 §5). REDIS_URL, when
    set, backs rate limits (and later call state/queues) so they hold
    across API replicas; unset = in-memory, single instance.
    LOG_FORMAT=json switches to structured JSON logs for production
    log pipelines; default text keeps local logs greppable."""
    redis_url: str | None = None
    log_format: str = "text"  # "text" | "json"


class AuthConfig(BaseModel):
    # JWT signing secret — environment only (JWT_SECRET), never in
    # config.yaml or git. Unset means an ephemeral per-process secret
    # (logins die on restart); see receptionist/auth.py.
    jwt_secret: str | None = None


class Settings(BaseModel):
    clinic: ClinicConfig = Field(default_factory=ClinicConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    plivo: PlivoConfig = Field(default_factory=PlivoConfig)
    twilio: TwilioConfig = Field(default_factory=TwilioConfig)
    stripe: StripeConfig = Field(default_factory=StripeConfig)
    billing: BillingConfig = Field(default_factory=BillingConfig)
    whatsapp: WhatsAppConfig = Field(default_factory=WhatsAppConfig)
    mcp: McpConfig = Field(default_factory=McpConfig)
    compliance: ComplianceConfig = Field(default_factory=ComplianceConfig)
    sentry: SentryConfig = Field(default_factory=SentryConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    reminders: ReminderConfig = Field(default_factory=ReminderConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    platform: PlatformConfig = Field(default_factory=PlatformConfig)

    @classmethod
    def load(cls, path: str | Path | None = None) -> Settings:
        """Load config.yaml (if it exists) and apply env overrides.

        A bad config fails fast here, at startup, with an error that
        names the bad field — never halfway through a patient call.
        """
        data: dict = {}
        config_path = Path(path) if path else Path("config.yaml")
        if config_path.exists():
            data = yaml.safe_load(config_path.read_text()) or {}
        try:
            settings = cls.model_validate(data)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
                for err in exc.errors()
            )
            raise ValueError(
                f"Invalid config in {config_path}: {details}"
            ) from exc

        # Environment overrides — this is how a deployment customises
        # the product without editing the YAML file.
        if os.getenv("CLINIC_DB_PATH"):
            settings.database.path = os.environ["CLINIC_DB_PATH"]
        if os.getenv("DATABASE_URL"):
            settings.database.url = os.environ["DATABASE_URL"]
        if os.getenv("JWT_SECRET"):
            settings.auth.jwt_secret = os.environ["JWT_SECRET"]
        if os.getenv("LLM_PROVIDER"):
            settings.llm.provider = os.environ["LLM_PROVIDER"]
        if os.getenv("OLLAMA_BASE_URL"):
            settings.llm.ollama_base_url = os.environ["OLLAMA_BASE_URL"]
        if os.getenv("OLLAMA_MODEL"):
            settings.llm.ollama_model = os.environ["OLLAMA_MODEL"]
        if os.getenv("GEMINI_MODEL"):
            settings.llm.gemini_model = os.environ["GEMINI_MODEL"]
        if os.getenv("STT_PROVIDER"):
            settings.voice.stt_provider = os.environ["STT_PROVIDER"]
        if os.getenv("TTS_PROVIDER"):
            settings.voice.tts_provider = os.environ["TTS_PROVIDER"]
        if os.getenv("SARVAM_STT_MODEL"):
            settings.voice.sarvam_stt_model = os.environ["SARVAM_STT_MODEL"]
        if os.getenv("SARVAM_TTS_MODEL"):
            settings.voice.sarvam_tts_model = os.environ["SARVAM_TTS_MODEL"]
        if os.getenv("DEEPGRAM_MODEL"):
            settings.voice.deepgram_model = os.environ["DEEPGRAM_MODEL"]
        if os.getenv("KOKORO_VOICE"):
            settings.voice.kokoro_voice = os.environ["KOKORO_VOICE"]
        # API keys / tokens: environment only, never config.yaml.
        if os.getenv("GEMINI_API_KEY"):
            settings.llm.gemini_api_key = os.environ["GEMINI_API_KEY"]
        if os.getenv("SARVAM_API_KEY"):
            settings.voice.sarvam_api_key = os.environ["SARVAM_API_KEY"]
        if os.getenv("DEEPGRAM_API_KEY"):
            settings.voice.deepgram_api_key = os.environ["DEEPGRAM_API_KEY"]
        if os.getenv("PLIVO_AUTH_TOKEN"):
            settings.plivo.auth_token = os.environ["PLIVO_AUTH_TOKEN"]
        if os.getenv("PLIVO_AUTH_ID"):
            settings.plivo.auth_id = os.environ["PLIVO_AUTH_ID"]
        if os.getenv("PLIVO_STREAM_URL"):
            settings.plivo.stream_url = os.environ["PLIVO_STREAM_URL"]
        if os.getenv("TWILIO_AUTH_TOKEN"):
            settings.twilio.auth_token = os.environ["TWILIO_AUTH_TOKEN"]
        if os.getenv("TWILIO_VERIFY_SIGNATURE"):
            settings.twilio.verify_signature = os.getenv(
                "TWILIO_VERIFY_SIGNATURE", "").strip().lower() in (
                "1", "true", "yes")
        if os.getenv("STRIPE_SECRET_KEY"):
            settings.stripe.secret_key = os.environ["STRIPE_SECRET_KEY"]
        if os.getenv("STRIPE_WEBHOOK_SECRET"):
            settings.stripe.webhook_secret = os.environ[
                "STRIPE_WEBHOOK_SECRET"]
        if os.getenv("RAZORPAY_KEY_ID"):
            settings.billing.key_id = os.environ["RAZORPAY_KEY_ID"]
        if os.getenv("RAZORPAY_KEY_SECRET"):
            settings.billing.key_secret = os.environ["RAZORPAY_KEY_SECRET"]
        if os.getenv("RAZORPAY_WEBHOOK_SECRET"):
            settings.billing.webhook_secret = os.environ[
                "RAZORPAY_WEBHOOK_SECRET"]
        if os.getenv("RAZORPAY_PLAN_ID"):
            settings.billing.plan_id = os.environ["RAZORPAY_PLAN_ID"]
        if os.getenv("BILLING_ENFORCED"):
            settings.billing.enforced = os.getenv(
                "BILLING_ENFORCED", "").strip().lower() in ("1", "true", "yes")
        if os.getenv("WHATSAPP_PHONE_NUMBER_ID"):
            settings.whatsapp.phone_number_id = os.environ[
                "WHATSAPP_PHONE_NUMBER_ID"]
        if os.getenv("WHATSAPP_ACCESS_TOKEN"):
            settings.whatsapp.access_token = os.environ[
                "WHATSAPP_ACCESS_TOKEN"]
        if os.getenv("WHATSAPP_APP_SECRET"):
            settings.whatsapp.app_secret = os.environ["WHATSAPP_APP_SECRET"]
        if os.getenv("WHATSAPP_VERIFY_TOKEN"):
            settings.whatsapp.verify_token = os.environ[
                "WHATSAPP_VERIFY_TOKEN"]
        if os.getenv("WHATSAPP_TEMPLATE_NAME"):
            settings.whatsapp.template_name = os.environ[
                "WHATSAPP_TEMPLATE_NAME"]
        if os.getenv("WHATSAPP_TEMPLATE_LANGUAGE"):
            settings.whatsapp.template_language = os.environ[
                "WHATSAPP_TEMPLATE_LANGUAGE"]
        if os.getenv("MCP_PORT"):
            settings.mcp.port = int(os.environ["MCP_PORT"])
        if os.getenv("DLT_ENFORCE_SENDING_WINDOW"):
            settings.compliance.enforce_sending_window = os.getenv(
                "DLT_ENFORCE_SENDING_WINDOW", "").strip().lower() in (
                "1", "true", "yes")
        if os.getenv("DLT_WINDOW_START"):
            settings.compliance.window_start = os.environ[
                "DLT_WINDOW_START"]
        if os.getenv("DLT_WINDOW_END"):
            settings.compliance.window_end = os.environ["DLT_WINDOW_END"]
        if os.getenv("SENTRY_DSN"):
            settings.sentry.dsn = os.environ["SENTRY_DSN"]
        if os.getenv("SENTRY_ENVIRONMENT"):
            settings.sentry.environment = os.environ["SENTRY_ENVIRONMENT"]
        if os.getenv("CORS_ORIGINS") is not None:
            raw = os.environ["CORS_ORIGINS"].strip()
            settings.security.cors_origins = (
                [o.strip() for o in raw.split(",") if o.strip()]
                if raw else [])
        for env_name, obj, attr in (
            ("HOSTED_LLM_BASE_URL", settings.llm, "hosted_base_url"),
            ("HOSTED_LLM_MODEL", settings.llm, "hosted_model"),
            ("HOSTED_LLM_API_KEY", settings.llm, "hosted_api_key"),
            ("HOSTED_STT_BASE_URL", settings.voice, "hosted_stt_base_url"),
            ("HOSTED_STT_MODEL", settings.voice, "hosted_stt_model"),
            ("HOSTED_STT_API_KEY", settings.voice, "hosted_stt_api_key"),
            ("HOSTED_TTS_BASE_URL", settings.voice, "hosted_tts_base_url"),
            ("HOSTED_TTS_MODEL", settings.voice, "hosted_tts_model"),
            ("HOSTED_TTS_API_KEY", settings.voice, "hosted_tts_api_key"),
            ("REDIS_URL", settings.platform, "redis_url"),
            ("LOG_FORMAT", settings.platform, "log_format"),
        ):
            if os.getenv(env_name):
                setattr(obj, attr, os.environ[env_name])
        settings.validate_for_startup()
        return settings

    def validate_for_startup(self) -> None:
        """Checks that only make sense for a running clinic (not for a
        bare Settings() in tests): at least one doctor, a supported
        LLM provider, sane reminder/LLM numbers."""
        if not self.clinic.doctors:
            raise ValueError(
                "Invalid config: clinic.doctors is empty — the clinic "
                "needs at least one doctor to take bookings."
            )
        if self.llm.provider not in ("stub", "ollama", "gemini", "hosted"):
            raise ValueError(
                f"Invalid config: llm.provider {self.llm.provider!r} "
                "(use 'stub', 'ollama', 'gemini' or 'hosted')."
            )
        if self.voice.stt_provider not in ("stub", "sarvam", "deepgram", "hosted"):
            raise ValueError(
                f"Invalid config: voice.stt_provider "
                f"{self.voice.stt_provider!r} "
                "(use 'stub', 'sarvam', 'deepgram' or 'hosted')."
            )
        if self.voice.tts_provider not in ("stub", "sarvam", "kokoro", "hosted"):
            raise ValueError(
                f"Invalid config: voice.tts_provider "
                f"{self.voice.tts_provider!r} "
                "(use 'stub', 'sarvam', 'kokoro' or 'hosted')."
            )
        if self.reminders.lead_hours < 0:
            raise ValueError(
                "Invalid config: reminders.lead_hours must be 0 or more, "
                f"got {self.reminders.lead_hours}."
            )
        if self.llm.timeout_s <= 0:
            raise ValueError(
                "Invalid config: llm.timeout_s must be more than 0, "
                f"got {self.llm.timeout_s}."
            )


def default_config_path() -> Path:
    """config.yaml next to the project root (or cwd when running tests)."""
    here = Path(__file__).resolve().parent.parent
    candidate = here / "config.yaml"
    return candidate if candidate.exists() else Path("config.yaml")
