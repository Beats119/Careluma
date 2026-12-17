"""MCP server: the clinic tools as a Model Context Protocol server.

Khushi asked for "MCPs wherever required" (Step 1 DV-1 deferred this
to Step 2, where the voice tools live). This server exposes the
booking operations as MCP tools, so an external LLM client (a
dashboard assistant in Step 3, Claude Desktop, any MCP client) can
book / reschedule / cancel / list appointments, list free slots,
send a reminder, and read clinic info — through the *same*
validation, tenancy and audit trail as the HTTP API. The tools do
not duplicate booking logic: they call
:mod:`receptionist.booking_service`, which the API also uses.

Auth + tenancy: every tool call authenticates a Bearer JWT (the same
JWT the HTTP API issues) and is scoped to that token's clinic.
- Streamable-HTTP transport: the client sends its own JWT per call
  (``ctx.headers["authorization"]``); the token is decoded with the
  app's JWT secret and the user must still exist and be active.
- stdio transport: there are no HTTP headers, so the server is
  launched with one operator JWT (``--token`` / ``MCP_TOKEN``) and
  every call runs as that user, scoped to that user's clinic.
  Stdio is therefore single-tenant by construction; HTTP is the
  multi-tenant mode.
A call with no/invalid token is refused; a user can never reach
another clinic's data because the store is re-scoped to the token's
clinic on every call (Postgres RLS is the second line of defence).

Where MCP does NOT fit (documented, not silently skipped):
- The voice pipeline itself is NOT an MCP client. The Receptionist
  state machine is the tool-caller on a call (deterministic, no
  network hop, no second brain) — putting it behind an MCP client
  would add latency and a new failure mode for zero benefit.
  Pipecat ships an MCP *client* service
  (``pipecat.services.mcp_service``); it was evaluated and not
  wired, for exactly that reason. If a future LLM brain replaces
  the state machine, that service is the integration point.
- No MCP client hook is added for any vendor: no vendor in this
  stack offers an MCP server that adds value here (Sarvam/Deepgram/
  Plivo/Gemini have REST APIs, not MCP servers, and their calls are
  already wrapped as adapters).

Run: ``python -m receptionist.mcp_server`` (stdio) or
``python -m receptionist.mcp_server --http`` (streamable HTTP on
127.0.0.1:8001 by default — see config.yaml ``mcp``).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from datetime import datetime

from mcp.server.mcpserver import Context, MCPServer

from . import billing, booking_service
from .auth import InvalidTokenError, TokenUser, decode_token
from .config import Settings, default_config_path
from .log import mask_phone
from .pgstore import PostgresStore
from .reminders import dispatch_reminder
from .sms import build_sms_sender
from .store_factory import build_store
from .timeutil import ensure_aware

logger = logging.getLogger(__name__)


class McpAuthError(ValueError):
    """Unauthenticated or cross-tenant MCP call. Raised by the tool
    wrappers; the MCP client sees it as a tool error."""


class ClinicTools:
    """The tool implementations: plain async functions taking an
    authenticated :class:`TokenUser`. No MCP types here, so tests
    call these directly and the MCP server is a thin wrapper."""

    def __init__(self, settings: Settings, store, auth_store,
                 jwt_secret: str, sms_sender=None, whatsapp_client=None):
        self.settings = settings
        self.store = store
        self.auth_store = auth_store
        self.jwt_secret = jwt_secret
        self.sms_sender = sms_sender or build_sms_sender()
        # WhatsApp client for reminders (None = not configured, SMS
        # only). Lazily built from the environment when the caller
        # does not inject one, so a missing WhatsApp setup never
        # breaks tool construction.
        self._whatsapp_client = whatsapp_client
        self._whatsapp_client_tried = whatsapp_client is not None

    # -- auth + scoping -------------------------------------------------
    def authenticate(self, token: str | None) -> TokenUser:
        """Decode a Bearer JWT into a TokenUser. Raises McpAuthError
        on missing/invalid/expired tokens and on deactivated or
        deleted accounts — exactly the HTTP API's rule."""
        if not token:
            raise McpAuthError(
                "unauthenticated: send a Bearer access token "
                "(POST /auth/login first).")
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        try:
            payload = decode_token(token, self.jwt_secret, "access")
        except InvalidTokenError as exc:
            raise McpAuthError(f"unauthenticated: {exc}") from exc
        user = self.auth_store.get_by_id(
            int(payload["sub"]), clinic_id=int(payload["clinic_id"]))
        if user is None or not user.is_active:
            raise McpAuthError(
                "unauthenticated: account not found or deactivated.")
        return TokenUser(id=user.id, email=user.email, role=user.role,
                         clinic_id=user.clinic_id)

    def scoped_store(self, user: TokenUser):
        """The store scoped to the caller's clinic. Postgres: a
        per-call view (RLS is the second line of defence). SQLite
        fallback: only clinic 1 exists; any other clinic is refused
        rather than silently served the wrong clinic's data."""
        if isinstance(self.store, PostgresStore):
            scoped = self.store.for_clinic(user.clinic_id)
            config = self._clinic_config(user)
            from .timeutil import get_tz

            scoped.tz = get_tz(config.timezone)
            return scoped
        if user.clinic_id != 1:
            raise McpAuthError(
                "this user belongs to a clinic that is not served by "
                "this single-clinic (SQLite) install.")
        return self.store

    def _clinic_config(self, user: TokenUser):
        """The clinic a tool call is validated against (Step 3,
        DV-9): the tenant's stored DB config on Postgres, the
        config.yaml clinic on the SQLite fallback."""
        if isinstance(self.store, PostgresStore):
            config = self.store.get_clinic_config(user.clinic_id)
            if config is not None:
                return config
        return self.settings.clinic

    # -- subscription gating (Step 4) -----------------------------------
    def _get_whatsapp_client(self):
        """The WhatsApp client for reminders, built once from the
        environment (None when WhatsApp is not configured)."""
        if not self._whatsapp_client_tried:
            self._whatsapp_client_tried = True
            from .whatsapp import NotConfiguredError, WhatsAppClient

            try:
                self._whatsapp_client = WhatsAppClient.from_env()
            except NotConfiguredError:
                self._whatsapp_client = None
        return self._whatsapp_client

    def _require_subscription(self, user: TokenUser) -> None:
        """Refuse a mutating tool when the clinic's subscription
        does not cover service (Step 4 gating). Demo mode
        (BILLING_ENFORCED=false) never refuses. Read-only tools do
        not call this. The MCP client sees the ValueError as a tool
        error with a plain-language message."""
        if not self.settings.billing.enforced:
            return
        if isinstance(self.store, PostgresStore):
            raw = self.store.for_clinic(
                user.clinic_id).get_subscription_state(user.clinic_id)
            state = billing.SubscriptionState(
                status=raw.get("status") or "not_configured",
                active=bool(raw.get("active")),
                subscription_id=raw.get("subscription_id"),
                current_period_end=raw.get("current_period_end"),
                past_due_since=raw.get("past_due_since"),
                grace_until=raw.get("grace_until"))
        else:
            state = billing.SubscriptionState()
        if not billing.is_service_allowed(
                state, self.settings.billing.enforced):
            raise ValueError(billing.gated_refusal_message(
                self._clinic_config(user).name))

    # -- tools ----------------------------------------------------------
    async def list_free_slots(self, user: TokenUser, doctor: str,
                              day: str) -> dict:
        """Free slots for ``doctor`` on ``day`` (YYYY-MM-DD)."""
        scoped = self.scoped_store(user)
        clinic = self._clinic_config(user)
        date = datetime.strptime(day, "%Y-%m-%d")
        slots = booking_service.list_free_slots(
            scoped, clinic, doctor, date)
        return {"doctor": doctor, "day": day,
                "slots": [s.isoformat() for s in slots]}

    async def book_appointment(self, user: TokenUser, patient_name: str,
                               phone: str, doctor: str, reason: str,
                               start: str) -> dict:
        """Book an appointment. ``start`` is an ISO datetime
        (clinic-local time when naive)."""
        self._require_subscription(user)
        scoped = self.scoped_store(user)
        clinic = self._clinic_config(user)
        start_dt = ensure_aware(datetime.fromisoformat(start),
                                clinic.timezone)
        appt = booking_service.book_appointment(
            scoped, clinic, patient_name, phone, doctor, reason,
            start_dt, actor=f"mcp:{user.email}")
        logger.info("mcp_booked id=%s user=%s phone=%s",
                    appt.id, user.email, mask_phone(phone))
        return booking_service.appointment_summary(appt)

    async def reschedule_appointment(self, user: TokenUser,
                                     appointment_id: int,
                                     new_start: str) -> dict:
        self._require_subscription(user)
        scoped = self.scoped_store(user)
        clinic = self._clinic_config(user)
        new_dt = ensure_aware(datetime.fromisoformat(new_start),
                              clinic.timezone)
        appt = booking_service.reschedule_appointment(
            scoped, appointment_id, new_dt, clinic,
            actor=f"mcp:{user.email}")
        logger.info("mcp_rescheduled id=%s user=%s", appt.id, user.email)
        return booking_service.appointment_summary(appt)

    async def cancel_appointment(self, user: TokenUser,
                                 appointment_id: int) -> dict:
        self._require_subscription(user)
        scoped = self.scoped_store(user)
        appt = booking_service.cancel_appointment(
            scoped, appointment_id, actor=f"mcp:{user.email}")
        if appt is None:
            raise ValueError(
                f"No active appointment with id {appointment_id} "
                f"in clinic {user.clinic_id}.")
        logger.info("mcp_cancelled id=%s user=%s", appt.id, user.email)
        return booking_service.appointment_summary(appt)

    async def list_appointments(self, user: TokenUser,
                                status: str | None = None,
                                doctor: str | None = None) -> dict:
        scoped = self.scoped_store(user)
        appts = booking_service.list_appointments(
            scoped, status=status, doctor=doctor)
        return {"appointments": [booking_service.appointment_summary(a)
                                 for a in appts]}

    async def send_reminder(self, user: TokenUser,
                            appointment_id: int) -> dict:
        """Send the reminder for one appointment now (WhatsApp first
        when configured + opted in, SMS fallback — see
        receptionist/reminders.py) and mark it sent, so the hourly
        job does not send it twice. The return contract is unchanged
        (appointment_id / sent / masked phone); the channel used is
        in the audit row."""
        self._require_subscription(user)
        scoped = self.scoped_store(user)
        appt = scoped.get_appointment(appointment_id)
        if appt is None:
            raise ValueError(
                f"No appointment with id {appointment_id} "
                f"in clinic {user.clinic_id}.")
        result = dispatch_reminder(
            scoped, appt, self._clinic_config(user).name,
            self.sms_sender, self._get_whatsapp_client(),
            actor=f"mcp:{user.email}")
        if not result.ok:
            raise ValueError(
                "reminder could not be sent (WhatsApp and SMS both "
                f"failed: {result.error}).")
        logger.info("mcp_reminder_sent id=%s user=%s phone=%s channel=%s",
                    appt.id, user.email, mask_phone(appt.phone),
                    result.channel)
        return {"appointment_id": appt.id, "sent": True,
                "phone": mask_phone(appt.phone)}

    async def get_clinic_info(self, user: TokenUser) -> dict:
        """Clinic facts (hours, doctors, fees) — the tenant's stored
        config on Postgres (DV-9), config.yaml on the SQLite
        fallback; the same config the voice pipeline answers FAQs
        from."""
        clinic = self._clinic_config(user)
        return {
            "clinic_id": user.clinic_id,
            "name": clinic.name,
            "phone": clinic.phone,
            "address": clinic.address,
            "hours": clinic.hours,
            "consultation_fee": clinic.consultation_fee,
            "doctors": [{"name": d.name, "specialty": d.specialty}
                        for d in clinic.doctors],
            "services": list(clinic.services),
            "timezone": clinic.timezone,
        }


def create_mcp_server(settings: Settings, store, auth_store,
                      jwt_secret: str, sms_sender=None,
                      service_token: str | None = None) -> MCPServer:
    """Build the MCP server. ``service_token`` is the stdio-mode
    identity (a JWT minted by the operator); when set it is
    validated at startup and used for every call. In HTTP mode it
    must be None — each call authenticates with its own token."""
    tools = ClinicTools(settings, store, auth_store, jwt_secret,
                        sms_sender)
    service_user: TokenUser | None = None
    if service_token is not None:
        service_user = tools.authenticate(service_token)
        logger.info("mcp_service_user email=%s clinic_id=%s",
                    service_user.email, service_user.clinic_id)

    server = MCPServer(name="clinic-receptionist",
                       instructions=(
                           "Clinic receptionist tools. Every tool is "
                           "scoped to the caller's clinic (from their "
                           "access token) and audited. Bookings follow "
                           "the clinic's doctors, hours and working "
                           "days; unknown doctors, past times and "
                           "closed days are rejected."))

    async def _user(ctx: Context) -> TokenUser:
        if service_user is not None:
            return service_user
        headers = ctx.headers or {}
        return tools.authenticate(headers.get("authorization"))

    @server.tool()
    async def list_free_slots(ctx: Context, doctor: str,
                              day: str) -> dict:
        """List free appointment slots for a doctor on a day
        (YYYY-MM-DD)."""
        return await tools.list_free_slots(await _user(ctx), doctor, day)

    @server.tool()
    async def book_appointment(ctx: Context, patient_name: str,
                               phone: str, doctor: str, reason: str,
                               start: str) -> dict:
        """Book an appointment. ``start`` is an ISO datetime
        (clinic-local when naive)."""
        return await tools.book_appointment(
            await _user(ctx), patient_name, phone, doctor, reason, start)

    @server.tool()
    async def reschedule_appointment(ctx: Context, appointment_id: int,
                                     new_start: str) -> dict:
        """Move an appointment to a new ISO datetime."""
        return await tools.reschedule_appointment(
            await _user(ctx), appointment_id, new_start)

    @server.tool()
    async def cancel_appointment(ctx: Context,
                                 appointment_id: int) -> dict:
        """Cancel an appointment."""
        return await tools.cancel_appointment(await _user(ctx),
                                              appointment_id)

    @server.tool()
    async def list_appointments(ctx: Context,
                                status: str | None = None,
                                doctor: str | None = None) -> dict:
        """List appointments of the caller's clinic (optional
        status/doctor filter)."""
        return await tools.list_appointments(await _user(ctx), status,
                                             doctor)

    @server.tool()
    async def send_reminder(ctx: Context,
                            appointment_id: int) -> dict:
        """Send the reminder SMS for one appointment now."""
        return await tools.send_reminder(await _user(ctx), appointment_id)

    @server.tool()
    async def get_clinic_info(ctx: Context) -> dict:
        """Clinic facts: hours, doctors, fees, services."""
        return await tools.get_clinic_info(await _user(ctx))

    return server


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Clinic receptionist MCP server")
    parser.add_argument("--http", action="store_true",
                        help="serve streamable HTTP instead of stdio")
    parser.add_argument("--host", default=None,
                        help="HTTP host (default: mcp.host from config)")
    parser.add_argument("--port", type=int, default=None,
                        help="HTTP port (default: mcp.port from config)")
    parser.add_argument("--token", default=None,
                        help="operator JWT for stdio mode "
                             "(or MCP_TOKEN env)")
    parser.add_argument("--config", default=None,
                        help="path to config.yaml")
    args = parser.parse_args()

    from .log import setup_logging

    setup_logging()
    settings = Settings.load(args.config or default_config_path())
    store = build_store(settings)
    from .store_factory import build_auth_store, build_jwt_secret

    auth_store = build_auth_store(settings)
    jwt_secret = build_jwt_secret(settings)
    service_token = args.token or os.getenv("MCP_TOKEN")
    if args.http and service_token:
        raise ValueError(
            "--token is for stdio mode only; HTTP mode authenticates "
            "each call with its own Bearer token.")
    server = create_mcp_server(settings, store, auth_store, jwt_secret,
                               service_token=service_token)
    if args.http:
        host = args.host or settings.mcp.host
        port = args.port or settings.mcp.port
        logger.info("mcp_http_listening host=%s port=%s", host, port)
        asyncio.run(server.run_streamable_http_async(host=host, port=port))
    else:
        logger.info("mcp_stdio_started")
        asyncio.run(server.run_stdio_async())


if __name__ == "__main__":  # pragma: no cover - exercised via tests/CLI
    main()
