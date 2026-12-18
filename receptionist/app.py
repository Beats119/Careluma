"""FastAPI app: bookings dashboard + Twilio voice webhooks.

Endpoints:
- GET  /                    bookings dashboard (plain HTML page) — auth required
- GET  /health              liveness + LLM status — public
- POST /auth/login          email + password -> access + refresh tokens
- POST /auth/refresh        refresh token -> new access token
- GET  /auth/me             the caller's account — auth required
- GET  /api/appointments    JSON list of appointments — auth, own clinic only
- POST /api/appointments    create a booking (JSON, strictly validated)
- GET  /api/calls           call logs (transcripts + outcomes) — auth
- GET  /api/audit           audit trail — owner role only
- POST /api/retention/purge purge expired call logs — owner only,
                            dry-run unless {"dry_run": false}
- GET  /api/users           users of the caller's clinic — owner role only
- POST /voice               Twilio voice webhook (TwiML in, TwiML out) — public,
                            X-Twilio-Signature verified when a token is set
- POST /voice/status        Twilio call-status callback — public, same check
- POST /plivo/answer       Plivo voice webhook (Plivo XML) — public,
                            X-Plivo-Signature-V3 verified when a token is set
- POST /plivo/hangup       Plivo stream hangup/status callback — public
- WS   /plivo/stream       Plivo media stream (WebSocket audio -> Pipecat
                            pipeline) — public, but only for a CallUUID that
                            went through a verified /plivo/answer

Auth (Step 1): every dashboard/API route requires a Bearer access
token and is scoped to the token's clinic — a user only ever sees
their own clinic's data. ``/health`` and the Twilio webhooks stay
public by design: ``/health`` carries no patient data, and Twilio
cannot present a JWT (webhook signature verification is Step 2/4
work). Validation policy for POST /api/appointments: FastAPI/Pydantic
rejects malformed bodies with 422; the endpoint additionally
rejects unknown doctors, past times, closed days and times outside
clinic hours with 422; a genuine double-booking returns 409.

Twilio flow: Twilio calls POST /voice when a patient dials the clinic
number. We answer with <Gather input="speech">, Twilio transcribes
the patient, and POSTs the text back to /voice as SpeechResult. We
run one Receptionist turn per request, keyed by CallSid, and reply
with the next <Say>/<Gather>. When the call ends, Twilio hits
/voice/status and we save the transcript.

Rate limits: 120/min on API routes, 10/min on /auth/login
(per-clinic + per-IP keys; see receptionist/ratelimit.py).

Run:  uvicorn receptionist.app:app --reload
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ValidationError, field_validator
from slowapi.errors import RateLimitExceeded

from . import billing, booking_service, metrics
from .adapters import build_llm_chain
from .auth import (
    InvalidCredentialsError,
    InvalidTokenError,
    TokenUser,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    require_roles,
)
from .compliance_intl import compliance_readiness
from .config import ClinicConfig, Doctor, Settings, default_config_path
from .conversation import Receptionist
from .db import ConflictError, Store
from .growth import (
    build_owner_digest,
    build_readiness,
    calculate_roi,
    demo_scenarios,
)
from .locales import get_locale
from .log import setup_logging
from .pgstore import PostgresStore
from .plivo import (
    plivo_answer_xml,
    plivo_empty_xml,
    plivo_refusal_xml,
    resolve_tenant,
    verify_plivo_signature,
)
from .providers import provider_readiness
from .ratelimit import API_LIMIT, LOGIN_LIMIT, WEBHOOK_LIMIT, make_limiter
from .retention import purge_expired_call_logs
from .sentry import init_sentry
from .store_factory import build_auth_store, build_jwt_secret, build_store
from .timeutil import ensure_aware, get_tz
from .twilio import verify_twilio_signature
from .voice_pipeline import PlivoMediaSession, audit_voice_call
from .whatsapp import (
    handle_delivery_statuses,
    handle_incoming_messages,
    verify_meta_signature,
)

logger = logging.getLogger(__name__)


def _clean_phone(value: str) -> str:
    """Strip spaces, dashes, brackets and a leading '+'; the stored
    form is digits only (10-15 digits)."""
    digits = re.sub(r"[\s\-()]", "", value)
    digits = digits.removeprefix("+")
    return digits


class BookingIn(BaseModel):
    """JSON body for POST /api/appointments. Defined at module level
    so FastAPI can resolve the annotation (a locally-defined model
    breaks under `from __future__ import annotations`)."""

    patient_name: str
    phone: str
    doctor: str
    reason: str = ""
    start: datetime
    # Step 4: the patient consents to WhatsApp reminders for this
    # booking. False by default — silence is not consent, and the
    # dispatcher never messages WhatsApp without this flag (or a
    # prior opt-in row). Recorded on the clinic's opt-in table.
    whatsapp_opt_in: bool = False

    @field_validator("patient_name", "doctor")
    @classmethod
    def _non_empty(cls, value: str, info) -> str:
        if not value.strip():
            raise ValueError(f"{info.field_name} must not be empty.")
        return value.strip()

    @field_validator("phone")
    @classmethod
    def _valid_phone(cls, value: str) -> str:
        digits = _clean_phone(value)
        if not digits.isdigit() or not 10 <= len(digits) <= 15:
            raise ValueError(
                "phone must be 10-15 digits "
                "(spaces, dashes and a leading '+' are allowed).")
        return digits


class LoginIn(BaseModel):
    email: str
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class RetentionPurgeIn(BaseModel):
    """Body for POST /api/retention/purge. ``dry_run`` defaults to
    True: an empty body only counts what would be deleted."""

    dry_run: bool = True


class RescheduleIn(BaseModel):
    """JSON body for PATCH /api/appointments/{id}: the new start."""

    start: datetime


class ClinicSettingsIn(BaseModel):
    """Partial per-clinic settings patch for PATCH
    /api/clinic/settings. Every field is optional; only the fields
    present are changed. The merged config is re-validated as a
    whole (see PostgresStore.update_clinic_config)."""

    name: str | None = None
    phone: str | None = None
    address: str | None = None
    hours: str | None = None
    consultation_fee: str | None = None
    doctors: list[Doctor] | None = None
    services: list[str] | None = None
    slot_minutes: int | None = None
    work_start: str | None = None
    work_end: str | None = None
    working_days: list[int] | None = None
    timezone: str | None = None
    plivo_number: str | None = None


def _validate_booking_time(clinic: ClinicConfig, start: datetime,
                           slot_minutes: int) -> None:
    """Business rules for a requested start time; 422 when broken.
    The rules live in :mod:`receptionist.booking_service` (shared
    with the MCP tools); this wrapper only translates ValueError
    into the API's HTTPException."""
    try:
        booking_service.validate_booking_time(clinic, start, slot_minutes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _tenant_config(store, clinic_id: int,
                   settings: Settings) -> ClinicConfig:
    """The clinic a request is validated against (Step 3, DV-9):
    the tenant's stored DB config on Postgres, the config.yaml
    clinic on the SQLite fallback (or when the row is missing)."""
    if isinstance(store, PostgresStore):
        config = store.get_clinic_config(clinic_id)
        if config is not None:
            return config
    return settings.clinic


def _tenant_context(store, user: TokenUser,
                    settings: Settings) -> tuple[ClinicConfig, object]:
    """(effective config, scoped store) for one request. The scoped
    store's timezone is set to the tenant's timezone, so UTC
    conversions at the DB boundary use the tenant's zone, not the
    default clinic's (a clinic in another timezone books correctly
    even though the store object was built from config.yaml)."""
    config = _tenant_config(store, user.clinic_id, settings)
    scoped = _scoped_store(store, user)
    if isinstance(scoped, PostgresStore):
        scoped.tz = get_tz(config.timezone)
    return config, scoped


def _voice_clinic(store, clinic_id: int,
                  settings: Settings) -> tuple[ClinicConfig, object]:
    """(effective config, scoped store) for a voice call for one
    clinic — same per-tenant rule as the API (DV-9), so the
    Receptionist answers FAQs and validates bookings against the
    clinic the patient actually dialled."""
    config = _tenant_config(store, clinic_id, settings)
    if isinstance(store, PostgresStore):
        scoped = store.for_clinic(clinic_id)
        scoped.tz = get_tz(config.timezone)
        return config, scoped
    return config, store


def _scoped_store(store, user: TokenUser):
    """The store scoped to the caller's clinic. Postgres: a
    per-request view sharing the engine. SQLite fallback: a single
    clinic exists (id 1 by convention); any other clinic id is
    refused rather than silently served the wrong clinic's data."""
    if isinstance(store, PostgresStore):
        return store.for_clinic(user.clinic_id)
    if user.clinic_id != 1:
        raise HTTPException(
            status_code=403,
            detail="this user belongs to a clinic that is not served "
                   "by this single-clinic (SQLite) install.")
    return store


def _subscription_state(store, clinic_id: int,
                        settings: Settings) -> billing.SubscriptionState:
    """One clinic's billing state for the gating decision. Postgres:
    the stored state. SQLite fallback: no billing data exists, so
    the honest 'not_configured' state — which is still allowed while
    BILLING_ENFORCED is False (demo mode) and refused when it is
    True (billing needs Postgres)."""
    if isinstance(store, PostgresStore):
        state = store.for_clinic(clinic_id).get_subscription_state(clinic_id)
        return billing.SubscriptionState(
            status=state.get("status") or "not_configured",
            active=bool(state.get("active")),
            subscription_id=state.get("subscription_id"),
            current_period_end=state.get("current_period_end"),
            past_due_since=state.get("past_due_since"),
            grace_until=state.get("grace_until"))
    return billing.SubscriptionState()


def _require_subscription(store, clinic_id: int, settings: Settings,
                          clinic_name: str) -> None:
    """Refuse (HTTP 402) when the clinic's subscription does not
    cover service. Demo mode (BILLING_ENFORCED=false) never refuses.
    Read-only endpoints do not call this — only paths that *do*
    work for the clinic (booking, voice) are gated."""
    state = _subscription_state(store, clinic_id, settings)
    if not billing.is_service_allowed(state, settings.billing.enforced):
        raise HTTPException(
            status_code=402,
            detail=billing.gated_refusal_message(clinic_name))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.load(default_config_path())
    setup_logging(log_format=settings.platform.log_format)
    # Step 5: Sentry is env-gated — no DSN means disabled, never a crash.
    sentry_enabled = init_sentry(settings.sentry.dsn,
                                 settings.sentry.environment)
    store = build_store(settings)
    auth_store = build_auth_store(settings)
    jwt_secret = build_jwt_secret(settings)
    # LLM chain: Gemini -> Ollama Qwen -> Stub (dead-man's switch).
    # With provider "stub" this is just the stub (demo/offline mode).
    llm = build_llm_chain(settings)
    # Effective voice providers (what the Pipecat factories actually
    # chose — "stub" when a key is unset, never a silent pretence).
    from .voice_pipeline import build_pipecat_stt, build_pipecat_tts

    _pipecat_stt, voice_stt = build_pipecat_stt(settings)
    _pipecat_tts, voice_tts = build_pipecat_tts(settings)
    if isinstance(store, Store) and store.degraded:
        logger.warning("app_started_degraded clinic=%s reason=%s",
                       settings.clinic.name, store.degraded_reason)
    # One live conversation per Twilio CallSid.
    calls: dict[str, Receptionist] = {}
    # One live conversation per Plivo CallUUID: {"receptionist": ...,
    # "clinic_id": ..., "created_at": ...}. Entries older than 10
    # minutes are pruned on /plivo/answer, so a stale CallUUID can
    # never open a media stream.
    plivo_calls: dict[str, dict] = {}

    # MCP (Step 3, DV-27): the clinic-tools MCP server is mounted in
    # this process at /mcp (streamable HTTP), so the dashboard and
    # the MCP tools share one API process, one store and one auth
    # layer. The standalone `python -m receptionist.mcp_server
    # --http` server still exists for clients that want a separate
    # process. Every tool call still authenticates with its own
    # Bearer JWT (see receptionist/mcp_server.py); mounting changes
    # the transport, not the auth.
    # The SDK's streamable-HTTP app only works with its lifespan
    # running (its session manager starts there), and Starlette does
    # not run a mounted app's lifespan — so the FastAPI lifespan
    # below enters the MCP app's lifespan explicitly. Without this
    # the mount answers 500 ("Task group is not initialized").
    mcp_app = None
    mcp_server = None
    if settings.mcp.enabled:
        from mcp.server.transport_security import TransportSecuritySettings

        from .mcp_server import create_mcp_server

        mcp_server = create_mcp_server(settings, store, auth_store,
                                       jwt_secret)
        # The SDK's DNS-rebinding check validates the Host header
        # against a fixed allow-list; the mounted app serves whatever
        # public host FastAPI is deployed behind, so the check is
        # disabled here (documented in DV-27). It is not the auth
        # layer: every MCP tool call still requires a valid Bearer
        # JWT for the caller's clinic, and the standalone server
        # keeps the SDK default.
        mcp_app = mcp_server.streamable_http_app(
            streamable_http_path="/",
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=False))

    @asynccontextmanager
    async def _lifespan(_app):
        if mcp_app is not None:
            async with mcp_app.router.lifespan_context(mcp_app):
                yield
        else:
            yield

    app = FastAPI(title=f"{settings.clinic.name} — AI Receptionist",
                  lifespan=_lifespan)
    app.state.store = store
    app.state.auth_store = auth_store
    app.state.jwt_secret = jwt_secret
    app.state.voice_stt = voice_stt
    app.state.voice_tts = voice_tts
    app.state.llm_chain = llm.provider_names
    app.state.sentry_enabled = sentry_enabled
    limiter = make_limiter(settings.platform.redis_url)
    app.state.limiter = limiter
    app.state.settings = settings
    # Step 5: CORS is same-origin by default — the Next.js dashboard
    # reaches FastAPI through its own same-origin proxy, so the API
    # needs no cross-origin access. Dev origins (localhost:3000)
    # are the default allowance; CORS_ORIGINS overrides explicitly.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.security.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"])

    # Step 5: security headers + Prometheus request metrics, one
    # middleware (outermost, so it covers CORS preflights too).
    # HSTS only matters over HTTPS; the header is harmless on plain
    # HTTP and correct once Caddy terminates TLS in production.
    @app.middleware("http")
    async def _security_and_metrics(request: Request, call_next):
        started = time.perf_counter()
        # Request ID (architecture v2 §5): echo the client's or mint
        # one; every response carries it so logs/support can join.
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        route_path = getattr(route, "path", None) or request.url.path
        metrics.observe_http(request.method, route_path,
                             response.status_code,
                             time.perf_counter() - started)
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains")
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = (
            "strict-origin-when-cross-origin")
        return response

    if mcp_app is not None:
        app.mount("/mcp", mcp_app)
        app.state.mcp_server = mcp_server

    @app.exception_handler(RateLimitExceeded)
    def _rate_limit_handler(request: Request, exc: RateLimitExceeded):
        return JSONResponse(
            {"error": "rate limit exceeded, slow down and retry."},
            status_code=429)

    def _audit_login(user_email: str, action: str,
                     clinic_id: int | None) -> None:
        """Login events go to the audit trail on Postgres; on the
        SQLite fallback they go to the application log."""
        if isinstance(store, PostgresStore):
            store.log_audit(actor=user_email, action=action,
                            entity_type="auth", clinic_id=clinic_id)
        else:
            logger.info("login_event action=%s actor=%s", action, user_email)

    # -- auth ---------------------------------------------------------
    @app.post("/auth/login")
    @limiter.limit(LOGIN_LIMIT)
    def login(request: Request, body: LoginIn) -> dict:
        try:
            user = auth_store.authenticate(body.email, body.password)
        except InvalidCredentialsError:
            _audit_login(body.email, "login_failed", None)
            raise HTTPException(status_code=401,
                                detail="invalid email or password.") from None
        _audit_login(user.email, "login_success", user.clinic_id)
        return {
            "access_token": create_access_token(user, jwt_secret),
            "refresh_token": create_refresh_token(user, jwt_secret),
            "token_type": "bearer",
            "role": user.role,
            "clinic_id": user.clinic_id,
        }

    @app.post("/auth/refresh")
    def refresh(request: Request, body: RefreshIn) -> dict:
        try:
            payload = decode_token(body.refresh_token, jwt_secret, "refresh")
        except InvalidTokenError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        user = auth_store.get_by_id(int(payload["sub"]),
                                    clinic_id=int(payload["clinic_id"]))
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=401,
                detail="account not found or deactivated.")
        return {
            "access_token": create_access_token(user, jwt_secret),
            "token_type": "bearer",
        }

    @app.get("/auth/me")
    def me(current: TokenUser = Depends(get_current_user)) -> dict:  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        return {"id": current.id, "email": current.email,
                "role": current.role, "clinic_id": current.clinic_id}

    # -- dashboard ----------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    @limiter.limit(API_LIMIT)
    def dashboard(request: Request,
                  current: TokenUser = Depends(get_current_user)) -> str:  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        scoped = _scoped_store(store, current)
        appointments = scoped.list_appointments()
        rows = "".join(
            "<tr>"
            f"<td>{a.start.strftime('%a %d %b, %I:%M %p')}</td>"
            f"<td>{html.escape(a.patient_name)}</td>"
            f"<td>{html.escape(a.doctor)}</td>"
            f"<td>{html.escape(a.reason)}</td>"
            f"<td>{html.escape(a.phone)}</td>"
            f"<td>{a.status}</td>"
            "</tr>"
            for a in appointments
        ) or "<tr><td colspan='6'>No appointments yet — run the demo.</td></tr>"
        banner = ""
        if isinstance(store, Store) and store.degraded:
            banner = (
                "<p style='background:#fff3cd;border:1px solid #e6a700;"
                "padding:.75rem'><strong>Warning: the database is "
                "unavailable, so bookings are NOT being saved.</strong> "
                f"Reason: {html.escape(store.degraded_reason)} "
                "Fix the database path and restart.</p>"
            )
        return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{html.escape(settings.clinic.name)} — Bookings</title>
<style>body{{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ccc;padding:.5rem;text-align:left}}
h1{{font-size:1.4rem}}</style></head>
<body><h1>{html.escape(settings.clinic.name)} — Appointments</h1>
{banner}
<p>{html.escape(settings.clinic.hours)} · {html.escape(settings.clinic.address)}</p>
<table><tr><th>When</th><th>Patient</th><th>Doctor</th><th>Reason</th><th>Phone</th><th>Status</th></tr>
{rows}</table>
<p><a href="/api/appointments">JSON</a> · <a href="/api/calls">Call logs</a> · <a href="/health">Health</a></p>
</body></html>"""

    @app.get("/health/live")
    def health_live() -> dict:
        """Liveness: process is up. No dependency checks — a load
        balancer must not kill replicas because the DB blinked."""
        return {"status": "ok"}

    @app.get("/health/ready")
    def health_ready():
        """Readiness: safe to send traffic. 503 when the database is
        degraded/unreachable so balancers drain this replica."""
        degraded = bool(isinstance(store, Store) and store.degraded)
        database = "degraded" if degraded else "ok"
        if not degraded and isinstance(store, PostgresStore):
            try:
                from sqlalchemy import text as _text

                with store.engine.connect() as conn:
                    conn.execute(_text("SELECT 1"))
            except Exception:  # noqa: BLE001 - readiness reports, not raises
                database = "unreachable"
        body = {"status": "ok" if database == "ok" else "not_ready",
                "database": database,
                "database_backend": "postgres" if isinstance(
                    store, PostgresStore) else "sqlite"}
        return JSONResponse(body,
                            status_code=200 if database == "ok" else 503)

    @app.get("/health")
    def health() -> dict:
        status: dict = {
            "clinic": settings.clinic.name,
            "llm_provider": settings.llm.provider,
            "llm_chain": llm.provider_names,
            "voice_stt": voice_stt,
            "voice_tts": voice_tts,
            "plivo_configured": bool(settings.plivo.auth_token),
            "appointments": len(store.list_appointments(status="booked")),
            "database_degraded": bool(
                isinstance(store, Store) and store.degraded),
            "database_backend": "postgres" if isinstance(
                store, PostgresStore) else "sqlite",
            "providers": provider_readiness(settings),
        }
        if hasattr(llm, "health"):
            chain_health = llm.health()  # type: ignore[attr-defined]
            status["llm"] = chain_health
            # Back-compat: the Ollama step's health under its old key
            # (older dashboards/tests read health["ollama"]).
            for step in chain_health.get("steps", []):
                if step.get("adapter") == "OllamaLlm":
                    status["ollama"] = {
                        k: v for k, v in step.items()
                        if k != "adapter"}
        return status

    @app.get("/metrics")
    def prometheus_metrics() -> Response:
        """Prometheus scrape endpoint (Step 5). Public by necessity
        — Prometheus scrapes it without a login — so in production
        restrict it at the reverse proxy (Caddy: only the monitoring
        network / localhost may reach /metrics). It carries no patient
        data: counters and latency histograms only, no labels with
        phones, names or clinic names."""
        metrics.update_db_pool_metrics(store)
        body, content_type = metrics.render_metrics()
        return Response(content=body, media_type=content_type)

    @app.get("/api/providers/readiness")
    @limiter.limit(API_LIMIT)
    def providers_readiness(
        request: Request,
        current: TokenUser = Depends(get_current_user),  # noqa: B008
    ) -> dict:
        """Provider slots (LLM/STT/TTS/telephony/messaging/payments):
        selected, kind, configured booleans, missing env names,
        fallback chains. Never secret values (architecture v2 §4)."""
        return provider_readiness(settings)

    # -- JSON API ------------------------------------------------------
    @app.get("/api/appointments")
    @limiter.limit(API_LIMIT)
    def list_appointments(
        request: Request,
        status: Literal["booked", "cancelled"] | None = None,
        doctor: str | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> list[dict]:
        scoped = _scoped_store(store, current)
        rows = scoped.list_appointments(status=status, doctor=doctor)
        return [a.to_dict() for a in rows[offset:offset + limit]]

    @app.post("/api/appointments")
    @limiter.limit(API_LIMIT)
    def create_appointment(request: Request, body: BookingIn,
                           current: TokenUser = Depends(get_current_user)):  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        # DV-9: validated against the requesting clinic's stored
        # config (doctors, hours, working days, slot length,
        # timezone) — config.yaml is only the seed/default.
        clinic, scoped = _tenant_context(store, current, settings)
        # Idempotency-Key (architecture v2 §5): a retried POST with
        # the same key+payload replays the original booking instead
        # of double-booking or 409ing; key reuse with a different
        # payload is a client error. Stored in the DB, so it holds
        # across API replicas.
        idem_key = request.headers.get("Idempotency-Key")
        idem_hash = None
        if idem_key:
            if len(idem_key) > 200:
                raise HTTPException(status_code=422,
                                    detail="Idempotency-Key too long.")
            idem_hash = hashlib.sha256(json.dumps(
                body.model_dump(mode="json"), sort_keys=True,
                default=str).encode()).hexdigest()
            existing = scoped.get_idempotency(current.clinic_id,
                                              idem_key)
            if existing is not None:
                if existing["request_hash"] != idem_hash:
                    raise HTTPException(
                        status_code=422,
                        detail="Idempotency-Key already used with a "
                               "different payload.")
                return JSONResponse(existing["response"],
                                    status_code=existing["status_code"])
        # Step 4: booking is a service path — an inactive /
        # past-due-beyond-grace clinic is refused with 402.
        _require_subscription(store, current.clinic_id, settings,
                              clinic.name)
        # A naive start is read as clinic-local time.
        start = ensure_aware(body.start, clinic.timezone)
        try:
            booking_service.validate_doctor(clinic, body.doctor)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _validate_booking_time(clinic, start, clinic.slot_minutes)
        end = start + timedelta(minutes=clinic.slot_minutes)
        try:
            if isinstance(scoped, PostgresStore):
                appt = scoped.create_appointment(
                    body.patient_name, body.phone, body.doctor,
                    body.reason, start, end, actor=current.email)
            else:
                appt = scoped.create_appointment(
                    body.patient_name, body.phone, body.doctor,
                    body.reason, start, end)
        except ConflictError as exc:
            logger.info("booking_conflict doctor=%s start=%s",
                        body.doctor, start.isoformat())
            metrics.BOOKING_CONFLICTS.inc()
            return JSONResponse({"error": str(exc)}, status_code=409)
        # Step 4: an explicit WhatsApp opt-in at booking time is
        # recorded for this clinic (never assumed from silence).
        if body.whatsapp_opt_in:
            from .whatsapp import set_opt_in

            set_opt_in(scoped, body.phone, True)
        metrics.BOOKINGS_CREATED.inc()
        payload = appt.to_dict()
        if idem_key and idem_hash:
            scoped.save_idempotency(current.clinic_id, idem_key,
                                    idem_hash, 200, payload)
        return payload

    @app.patch("/api/appointments/{appointment_id}")
    @limiter.limit(API_LIMIT)
    def reschedule_appointment(request: Request, appointment_id: int,
                               body: RescheduleIn,
                               current: TokenUser = Depends(get_current_user)):  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        """Move a booking to a new start (same doctor, same slot
        length). The new time goes through the tenant's own time
        rules; a missing/cancelled booking is 404, a clash is 409."""
        clinic, scoped = _tenant_context(store, current, settings)
        # Step 4: rescheduling is a service path too — same gate.
        _require_subscription(store, current.clinic_id, settings,
                              clinic.name)
        new_start = ensure_aware(body.start, clinic.timezone)
        try:
            appt = booking_service.reschedule_appointment(
                scoped, appointment_id, new_start, clinic,
                actor=current.email)
        except ConflictError as exc:
            metrics.BOOKING_CONFLICTS.inc()
            return JSONResponse({"error": str(exc)}, status_code=409)
        except ValueError as exc:
            if ("No appointment" in str(exc)
                    or "cancelled" in str(exc).lower()):
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        metrics.BOOKINGS_RESCHEDULED.inc()
        return booking_service.appointment_summary(appt)

    @app.delete("/api/appointments/{appointment_id}")
    @limiter.limit(API_LIMIT)
    def cancel_appointment(request: Request, appointment_id: int,
                           current: TokenUser = Depends(get_current_user)):  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        """Cancel a booking. 404 when there is no active booking
        with that id in the caller's clinic."""
        scoped = _scoped_store(store, current)
        appt = booking_service.cancel_appointment(
            scoped, appointment_id, actor=current.email)
        if appt is None:
            raise HTTPException(
                status_code=404,
                detail=f"No active appointment with id {appointment_id}.")
        metrics.BOOKINGS_CANCELLED.inc()
        return booking_service.appointment_summary(appt)

    # -- per-clinic settings (DV-9) ------------------------------------
    @app.get("/api/clinic/settings")
    @limiter.limit(API_LIMIT)
    def get_clinic_settings(
        request: Request,
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """The caller's clinic config + subscription state. Any role
        in the clinic may read it; only the token's own clinic is
        ever returned (there is no clinic id in the URL to abuse)."""
        if isinstance(store, PostgresStore):
            payload = store.get_clinic_settings(current.clinic_id)
            if payload is not None:
                return payload
        data = settings.clinic.model_dump()
        data["clinic_id"] = current.clinic_id
        data["plivo_number"] = None
        data["subscription_active"] = False
        data["subscription_status"] = "not_configured"
        data["subscription_id"] = None
        data["current_period_end"] = None
        data["grace_until"] = None
        data["past_due_since"] = None
        return data

    @app.patch("/api/clinic/settings")
    @limiter.limit(API_LIMIT)
    def update_clinic_settings(
        request: Request, body: ClinicSettingsIn,
        current: TokenUser = Depends(require_roles("owner")),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Owner-only. The SQLite fallback has no clinics table, so
        per-clinic settings need Postgres (same 404 shape as the
        audit endpoint). The merged config is re-validated as a
        whole; a bad patch is 422 and changes nothing."""
        if not isinstance(store, PostgresStore):
            raise HTTPException(
                status_code=404,
                detail="per-clinic settings need the Postgres backend "
                       "(set DATABASE_URL).")
        patch = body.model_dump(exclude_unset=True)
        if not patch:
            raise HTTPException(status_code=422,
                                detail="nothing to update.")
        try:
            payload = store.update_clinic_config(current.clinic_id, patch)
        except (ValueError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if payload is None:
            raise HTTPException(status_code=404,
                                detail="clinic not found.")
        store.log_audit(actor=current.email,
                        action="clinic_settings_updated",
                        entity_type="clinic",
                        entity_id=str(current.clinic_id),
                        clinic_id=current.clinic_id)
        return payload

    @app.get("/api/calls")
    @limiter.limit(API_LIMIT)
    def list_calls(request: Request,
                   limit: int = Query(default=100, ge=1, le=500),
                   offset: int = Query(default=0, ge=0),
                   current: TokenUser = Depends(get_current_user)) -> list[dict]:  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
        rows = _scoped_store(store, current).list_call_logs()
        return rows[offset:offset + limit]

    @app.get("/api/audit")
    def list_audit(
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        current: TokenUser = Depends(require_roles("owner")),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> list[dict]:
        if not isinstance(store, PostgresStore):
            raise HTTPException(
                status_code=404,
                detail="audit trail needs the Postgres backend "
                       "(set DATABASE_URL).")
        rows = store.for_clinic(current.clinic_id).list_audit(
            limit=limit + offset)
        return rows[offset:offset + limit]

    @app.post("/api/retention/purge")
    @limiter.limit(API_LIMIT)
    def retention_purge(
        request: Request, body: RetentionPurgeIn | None = None,
        current: TokenUser = Depends(require_roles("owner")),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Owner-only retention purge for the caller's clinic: call
        logs/transcripts older than the clinic's retention window
        (clinic.retention_days, else the country default). Dry-run
        unless the body says {"dry_run": false}; an execute run
        deletes and writes a retention_purge_executed audit event
        (Postgres). Only the token's own clinic is ever purged."""
        clinic, scoped = _tenant_context(store, current, settings)
        return purge_expired_call_logs(
            scoped, clinic, dry_run=(body.dry_run if body else True),
            actor=current.email, clinic_id=current.clinic_id)

    @app.get("/api/users")
    def list_users(
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        current: TokenUser = Depends(require_roles("owner")),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> list[dict]:
        users = auth_store.list_users(current.clinic_id)[offset:offset + limit]
        return [{"id": u.id, "email": u.email, "role": u.role,
                 "is_active": u.is_active} for u in users]

    # -- growth / readiness / demo (v2 trust layer) ---------------------
    @app.get("/api/growth/roi")
    @limiter.limit(API_LIMIT)
    def growth_roi(
        request: Request,
        country: str = Query(default="IN", max_length=8),
        missed_calls_per_day: float | None = Query(default=None, ge=0, le=500),
        booking_conversion_rate: float | None = Query(default=None, ge=0, le=1),
        average_value: float | None = Query(default=None, gt=0, le=1000000),
        average_value_inr: float | None = Query(default=None, gt=0, le=1000000),
        working_days_per_month: int | None = Query(default=None, ge=1, le=31),
        monthly_fee: float | None = Query(default=None, ge=0, le=1000000),
        monthly_fee_inr: float | None = Query(default=None, ge=0, le=1000000),
        setup_fee: float | None = Query(default=None, ge=0, le=1000000),
        setup_fee_inr: float | None = Query(default=None, ge=0, le=1000000),
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Missed-call ROI from the owner's own assumptions, per
        country/currency. Pure math, no patient data. Foreign
        pricing defaults are the approved founding pilot prices."""
        _scoped_store(store, current)  # tenant check
        try:
            return calculate_roi(
                country=country,
                missed_calls_per_day=missed_calls_per_day,
                booking_conversion_rate=booking_conversion_rate,
                average_value=average_value,
                average_value_inr=average_value_inr,
                working_days_per_month=working_days_per_month,
                monthly_fee=monthly_fee, monthly_fee_inr=monthly_fee_inr,
                setup_fee=setup_fee, setup_fee_inr=setup_fee_inr)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/growth/owner-digest")
    @limiter.limit(API_LIMIT)
    def growth_owner_digest(
        request: Request,
        average_value_inr: float = Query(default=1200, gt=0, le=1000000),
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Owner digest from existing appointments/calls. Phone
        numbers are masked in priority/recall/risk outputs."""
        clinic, scoped = _tenant_context(store, current, settings)
        return build_owner_digest(
            scoped.list_appointments(), scoped.list_call_logs(),
            clinic=clinic, average_value_inr=average_value_inr)

    @app.get("/api/readiness")
    @limiter.limit(API_LIMIT)
    def readiness(
        request: Request,
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Ship-readiness: demo-ready vs live-ready, no secret values."""
        clinic, _scoped = _tenant_context(store, current, settings)
        return build_readiness(
            settings,
            database_backend=(
                "postgres" if isinstance(store, PostgresStore)
                else "sqlite"),
            database_degraded=bool(
                isinstance(store, Store) and store.degraded),
            voice_stt=voice_stt, voice_tts=voice_tts,
            llm_chain=llm.provider_names, clinic=clinic)

    @app.get("/api/compliance/readiness")
    @limiter.limit(API_LIMIT)
    def compliance_readiness_endpoint(
        request: Request,
        country: str = Query(default="US", max_length=8),
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Per-country compliance gates: demo-ready vs live-ready.
        Never claims HIPAA/GDPR compliance; no secret values."""
        clinic, _scoped = _tenant_context(store, current, settings)
        try:
            return compliance_readiness(
                country,
                disclosure_enabled=clinic.disclosure_enabled,
                retention_days=clinic.retention_days)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/demo/scenarios")
    @limiter.limit(API_LIMIT)
    def demo_scenario_list(
        request: Request,
        country: str = Query(default="IN", max_length=8),
        current: TokenUser = Depends(get_current_user),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Scripted sales-demo scenarios and expected outcomes."""
        _scoped_store(store, current)  # tenant check
        try:
            locale = get_locale(country)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"country": locale.country, "locale": locale.as_dict(),
                "scenarios": demo_scenarios(country=locale.country)}

    # -- billing (Step 4: Razorpay) --------------------------------------
    @app.get("/api/billing")
    def get_billing(
        request: Request,
        current: TokenUser = Depends(require_roles("owner")),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """The clinic's billing state + payment history (owner only).
        ``configured`` is False until Razorpay keys exist; the plan
        is the current offer (₹5,000/month + ₹15,000 setup); the
        history is the stored webhook events for this clinic."""
        state = _subscription_state(store, current.clinic_id, settings)
        events: list[dict] = []
        if isinstance(store, PostgresStore):
            events = store.for_clinic(
                current.clinic_id).list_billing_events(current.clinic_id)
        return {
            "configured": bool(settings.billing.key_id
                               and settings.billing.key_secret),
            "billing_enforced": bool(settings.billing.enforced),
            "plan_name": billing.PLAN_NAME,
            "plan_amount_paise": billing.PLAN_AMOUNT_PAISE,
            "plan_interval": billing.PLAN_INTERVAL,
            "setup_fee_paise": billing.SETUP_FEE_PAISE,
            "currency": billing.PLAN_CURRENCY,
            "status": state.status,
            "subscription_active": state.active,
            "subscription_id": state.subscription_id,
            "current_period_end": (
                state.current_period_end.isoformat()
                if state.current_period_end is not None else None),
            "grace_until": (
                state.grace_until.isoformat()
                if state.grace_until is not None else None),
            "past_due_since": (
                state.past_due_since.isoformat()
                if state.past_due_since is not None else None),
            "grace_days": billing.GRACE_DAYS,
            "events": events,
        }

    @app.post("/api/billing/subscribe")
    @limiter.limit(API_LIMIT)
    def subscribe(
        request: Request,
        current: TokenUser = Depends(require_roles("owner")),  # noqa: B008 - FastAPI Depends() in defaults is the documented idiom
    ) -> dict:
        """Owner-only. Starts the real Razorpay checkout: creates a
        subscription and returns its payment link (``short_url``).
        The clinic is NOT marked active here — only a verified
        ``subscription.activated`` webhook does that. When Razorpay
        is not configured this is an honest 503, never a fake
        checkout; billing also needs the Postgres backend."""
        if not isinstance(store, PostgresStore):
            raise HTTPException(
                status_code=503,
                detail="billing needs the Postgres backend "
                       "(set DATABASE_URL).")
        try:
            client = billing.build_razorpay_client(settings)
        except billing.NotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        try:
            result = client.create_subscription(
                notes={"clinic_id": str(current.clinic_id)})
        except Exception as exc:
            logger.warning("razorpay_subscribe_failed clinic_id=%s "
                           "error=%s", current.clinic_id, exc)
            raise HTTPException(
                status_code=502,
                detail="Razorpay could not create the subscription — "
                       "try again later.") from exc
        scoped = store.for_clinic(current.clinic_id)
        scoped.update_subscription(
            current.clinic_id, status="created",
            subscription_id=result["subscription_id"], active=False)
        scoped.log_audit(
            actor=current.email, action="billing_subscribe_started",
            entity_type="subscription",
            entity_id=result["subscription_id"],
            details={"plan": billing.PLAN_NAME},
            clinic_id=current.clinic_id)
        return result

    # -- Twilio voice webhooks -----------------------------------------
    def twiml_say_and_gather(text: str) -> str:
        safe = html.escape(text)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            f"<Say>{safe}</Say>"
            '<Gather input="speech" speechTimeout="auto" '
            'action="/voice" method="POST" />'
            "</Response>"
        )

    def twiml_say(text: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            f"<Say>{html.escape(text)}</Say>"
            "</Response>"
        )

    def _twilio_signature_ok(request: Request, params: dict) -> bool:
        """X-Twilio-Signature gate, mirroring the Plivo one: with a
        token configured a bad/missing signature is refused; with
        none, the webhook is accepted with a loud warning (demo)."""
        if not settings.twilio.verify_signature:
            return True
        if verify_twilio_signature(settings.twilio.auth_token,
                                   str(request.url), params,
                                   request.headers):
            if not settings.twilio.auth_token:
                logger.warning(
                    "twilio_signature_unverified: no TWILIO_AUTH_TOKEN "
                    "configured — accepting webhook unverified "
                    "(dev/demo mode only).")
            return True
        logger.warning("twilio_signature_rejected url=%s",
                       str(request.url))
        metrics.WEBHOOKS.labels(provider="twilio",
                                status="failure").inc()
        return False

    @app.post("/voice", response_class=PlainTextResponse)
    @limiter.limit(WEBHOOK_LIMIT)
    async def voice_webhook(request: Request) -> str:
        form = await request.form()
        if not _twilio_signature_ok(
                request, {k: str(v) for k, v in form.multi_items()}):
            return PlainTextResponse(
                "forbidden: bad Twilio signature.", status_code=403)
        call_sid = str(form.get("CallSid", "unknown"))
        speech = str(form.get("SpeechResult", "") or "").strip()

        receptionist = calls.get(call_sid)
        if receptionist is None:
            # DV-9: the clinic the call belongs to (the default
            # clinic on the Twilio fallback path) supplies the
            # config the Receptionist validates against.
            default_id = store.clinic_id if isinstance(
                store, PostgresStore) else 1
            clinic_cfg, scoped = _voice_clinic(store, default_id, settings)
            # Step 4: a gated clinic's callers hear a polite refusal
            # instead of a receptionist (no Gather — the call ends).
            _state = _subscription_state(store, default_id, settings)
            if not billing.is_service_allowed(
                    _state, settings.billing.enforced):
                return twiml_say(
                    billing.gated_refusal_message(clinic_cfg.name)
                    + " Goodbye.")
            receptionist = Receptionist(
                clinic_cfg, scoped, llm,
                caller_phone=str(form.get("From", "")),
            )
            calls[call_sid] = receptionist
            logger.info("voice_call_started call_sid=%s", call_sid)
            reply = receptionist.start()
            return twiml_say_and_gather(reply)

        reply = receptionist.handle(speech)
        if receptionist.state == "DONE":
            receptionist.finish()
            calls.pop(call_sid, None)
            logger.info("voice_call_finished call_sid=%s outcome=%s",
                        call_sid, receptionist.outcome)
            return twiml_say(reply + " Goodbye.")
        return twiml_say_and_gather(reply)

    @app.post("/voice/status")
    @limiter.limit(WEBHOOK_LIMIT)
    async def voice_status(request: Request) -> dict:
        form = await request.form()
        if not _twilio_signature_ok(
                request, {k: str(v) for k, v in form.multi_items()}):
            return JSONResponse(
                {"error": "forbidden: bad Twilio signature."},
                status_code=403)
        call_sid = str(form.get("CallSid", "unknown"))
        status = str(form.get("CallStatus", ""))
        receptionist = calls.pop(call_sid, None)
        if receptionist is not None:
            receptionist.finish()
            logger.info("voice_call_status call_sid=%s status=%s outcome=%s",
                        call_sid, status, receptionist.outcome)
        return {"ok": True, "call_sid": call_sid, "status": status}

    # -- Plivo voice webhooks ----------------------------------------
    # Plivo is the primary telephony path (Indian number); Twilio
    # above stays as the fallback. /plivo/answer is public by
    # necessity (Plivo cannot present a JWT) and is protected by
    # Plivo's V3 webhook signature instead — see receptionist/plivo.py.

    def _plivo_stream_url(request: Request) -> str:
        if settings.plivo.stream_url:
            return settings.plivo.stream_url
        base = str(request.base_url).rstrip("/")
        if base.startswith("https://"):
            base = "wss://" + base[len("https://"):]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://"):]
        return base + "/plivo/stream"

    @app.post("/plivo/answer", response_class=PlainTextResponse)
    @limiter.limit(WEBHOOK_LIMIT)
    async def plivo_answer(request: Request) -> str:
        form = await request.form()
        params = {k: str(v) for k, v in form.multi_items()}
        if settings.plivo.verify_signature and not verify_plivo_signature(
                settings.plivo.auth_token, str(request.url), params,
                request.headers):
            if settings.plivo.auth_token:
                logger.warning(
                    "plivo_signature_rejected url=%s", str(request.url))
                metrics.WEBHOOKS.labels(provider="plivo",
                                        status="failure").inc()
                return PlainTextResponse(
                    "forbidden: bad Plivo signature.", status_code=403)
            logger.warning(
                "plivo_signature_unverified: no PLIVO_AUTH_TOKEN "
                "configured — accepting webhook unverified "
                "(dev/demo mode only).")
        call_uuid = str(form.get("CallUUID", "unknown"))
        caller = str(form.get("From", ""))
        to_number = str(form.get("To", "") or "")
        # Prune stale calls so a dead CallUUID can never open a stream.
        now = datetime.now(UTC)
        stale = [k for k, v in plivo_calls.items()
                 if (now - v["created_at"]).total_seconds() > 600]
        for key in stale:
            plivo_calls.pop(key, None)
        default_clinic_id = store.clinic_id if isinstance(
            store, PostgresStore) else 1
        clinic_id = resolve_tenant(store, to_number, default_clinic_id)
        # DV-9: the clinic the patient dialled supplies the config
        # (doctors, hours, timezone) the Receptionist uses.
        clinic_cfg, scoped = _voice_clinic(store, clinic_id, settings)
        # Step 4: a gated clinic's callers hear a polite refusal
        # and the call hangs up (no media stream is opened).
        _state = _subscription_state(store, clinic_id, settings)
        if not billing.is_service_allowed(
                _state, settings.billing.enforced):
            logger.info("plivo_call_refused_gated call_uuid=%s clinic_id=%s",
                        call_uuid, clinic_id)
            metrics.WEBHOOKS.labels(provider="plivo",
                                    status="success").inc()
            return plivo_refusal_xml(
                billing.gated_refusal_message(clinic_cfg.name))
        receptionist = Receptionist(
            clinic_cfg, scoped, llm, caller_phone=caller)
        greeting = receptionist.start()
        plivo_calls[call_uuid] = {
            "receptionist": receptionist, "clinic_id": clinic_id,
            "created_at": now}
        logger.info("plivo_call_started call_uuid=%s clinic_id=%s",
                    call_uuid, clinic_id)
        metrics.WEBHOOKS.labels(provider="plivo", status="success").inc()
        callback_url = str(request.url_for("plivo_hangup"))
        return plivo_answer_xml(greeting, _plivo_stream_url(request),
                                callback_url)

    @app.post("/plivo/hangup", response_class=PlainTextResponse)
    @limiter.limit(WEBHOOK_LIMIT)
    async def plivo_hangup(request: Request) -> str:
        form = await request.form()
        call_uuid = str(form.get("CallUUID", "unknown"))
        entry = plivo_calls.pop(call_uuid, None)
        if entry is not None:
            receptionist = entry["receptionist"]
            outcome = receptionist.finish()
            scoped = (store.for_clinic(entry["clinic_id"])
                      if isinstance(store, PostgresStore) else store)
            audit_voice_call(scoped, receptionist.caller_phone, outcome)
            logger.info("plivo_call_finished call_uuid=%s outcome=%s",
                        call_uuid, outcome)
        return plivo_empty_xml()

    @app.websocket("/plivo/stream")
    async def plivo_stream(websocket: WebSocket) -> None:
        session = PlivoMediaSession(websocket, settings, plivo_calls)
        try:
            await session.run()
        except Exception as exc:  # noqa: BLE001 - close cleanly
            logger.warning("plivo_stream_error error=%s", exc)
            try:
                await websocket.close(code=1011)
            except Exception as close_exc:  # noqa: BLE001 - already closed
                logger.debug("plivo_stream_close_failed error=%s", close_exc)

    # -- Razorpay webhook (Step 4) --------------------------------------
    # Public by necessity (Razorpay cannot present a JWT) and
    # protected by its HMAC-SHA256 signature instead. Fails closed:
    # with no webhook secret configured, or a missing/bad signature,
    # or a malformed body, the event is refused — an unverified
    # billing event is never applied, not even in demo mode.
    @app.post("/razorpay/webhook")
    @limiter.limit(WEBHOOK_LIMIT)
    async def razorpay_webhook(request: Request):
        raw = await request.body()
        secret = settings.billing.webhook_secret
        if not secret or not settings.billing.key_id:
            metrics.WEBHOOKS.labels(provider="razorpay",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "billing not configured — set "
                          "RAZORPAY_KEY_ID and RAZORPAY_WEBHOOK_SECRET."},
                status_code=503)
        signature = request.headers.get("x-razorpay-signature")
        if not billing.verify_webhook_signature(raw, signature, secret):
            logger.warning("razorpay_webhook_rejected_bad_signature")
            metrics.WEBHOOKS.labels(provider="razorpay",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "invalid Razorpay webhook signature."},
                status_code=401)
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            metrics.WEBHOOKS.labels(provider="razorpay",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "malformed JSON body."}, status_code=400)
        if not isinstance(payload, dict):
            metrics.WEBHOOKS.labels(provider="razorpay",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "webhook body must be a JSON object."},
                status_code=400)
        if not isinstance(store, PostgresStore):
            metrics.WEBHOOKS.labels(provider="razorpay",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "billing webhooks need the Postgres backend "
                          "(set DATABASE_URL)."}, status_code=503)
        try:
            result = billing.apply_webhook_event(store, payload)
        except billing.BillingError as exc:
            metrics.WEBHOOKS.labels(provider="razorpay",
                                    status="failure").inc()
            return JSONResponse({"error": str(exc)}, status_code=400)
        metrics.WEBHOOKS.labels(provider="razorpay",
                                status="success").inc()
        return {"ok": True, **result}

    # -- WhatsApp webhook (Step 4) ---------------------------------------
    # GET: Meta's verification handshake — echo hub.challenge when
    # hub.verify_token matches WHATSAPP_VERIFY_TOKEN.
    # POST: delivery statuses + incoming messages, verified with
    # X-Hub-Signature-256 (App Secret). Fails closed with no secret.
    # Step 4 limit: one WhatsApp sender per install, so statuses and
    # STOP replies are attributed to the default clinic (DV-41).
    @app.get("/whatsapp/webhook")
    async def whatsapp_webhook_verify(request: Request):
        mode = request.query_params.get("hub.mode")
        token = request.query_params.get("hub.verify_token")
        challenge = request.query_params.get("hub.challenge", "")
        if (mode == "subscribe"
                and settings.whatsapp.verify_token
                and token == settings.whatsapp.verify_token):
            return PlainTextResponse(challenge)
        return PlainTextResponse("forbidden: bad verify token.",
                                 status_code=403)

    @app.post("/whatsapp/webhook")
    @limiter.limit(WEBHOOK_LIMIT)
    async def whatsapp_webhook(request: Request):
        raw = await request.body()
        secret = settings.whatsapp.app_secret
        if not secret:
            metrics.WEBHOOKS.labels(provider="whatsapp",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "WhatsApp webhook not configured — set "
                          "WHATSAPP_APP_SECRET."}, status_code=503)
        signature = request.headers.get("x-hub-signature-256")
        if not verify_meta_signature(raw, signature, secret):
            logger.warning("whatsapp_webhook_rejected_bad_signature")
            metrics.WEBHOOKS.labels(provider="whatsapp",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "invalid Meta webhook signature."},
                status_code=401)
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            metrics.WEBHOOKS.labels(provider="whatsapp",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "malformed JSON body."}, status_code=400)
        if not isinstance(payload, dict):
            metrics.WEBHOOKS.labels(provider="whatsapp",
                                    status="failure").inc()
            return JSONResponse(
                {"error": "webhook body must be a JSON object."},
                status_code=400)
        scoped = (store.for_clinic(store.clinic_id)
                  if isinstance(store, PostgresStore) else store)
        statuses: list[dict] = []
        opt_outs: list[dict] = []
        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                statuses.extend(
                    handle_delivery_statuses(scoped, value))
                opt_outs.extend(handle_incoming_messages(scoped, value))
        metrics.WEBHOOKS.labels(provider="whatsapp",
                                status="success").inc()
        return {"ok": True, "statuses": len(statuses),
                "opt_outs": len(opt_outs)}

    return app


app = create_app()
