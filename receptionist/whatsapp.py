"""Meta WhatsApp Cloud API reminders (Step 4).

Reminders are 1:1 appointment reminders only — no bulk, no blasts,
no marketing messages. One template, one utility category, sent
inside Meta's rules:

- **Template.** ``APPOINTMENT_REMINDER_TEMPLATE`` below is the
  template text to submit to Meta for approval (utility category).
  Sending uses the template *name* + language + parameters, never a
  free-form body — business-initiated messages outside the 24-hour
  customer-service window must use an approved template, and this is
  that template. Until Meta approves it, no WhatsApp reminder can be
  sent; the dispatcher falls back to SMS. The template is defined
  here so the submission text and the sent parameters can never
  drift apart.
- **Opt-in.** A patient is messaged on WhatsApp only when they opted
  in (recorded at booking time via ``whatsapp_opt_in`` on the booking
  API, or by replying to a reminder). Opt-out is respected
  immediately: replying STOP / UNSUBSCRIBE / OPT OUT to a reminder
  flips the flag off via the webhook, and the dispatcher checks the
  flag on every send. Never message an opted-out number.
- **24-hour window.** A reminder is a business-initiated utility
  message, so it is charged at the utility rate (₹0.115/msg, 1 Oct
  2026 rate card, +18% GST — research report §4) whether or not the
  patient replied recently. Service replies *inside* a patient's
  24-hour window would also be utility rate since 1 Oct 2026; this
  module sends template reminders only, so the window does not gate
  sending — it is documented here because the *reply* path (a
  patient writing back) is a service conversation, not a template.
- **Delivery status.** Meta reports sent/delivered/read/failed on
  the webhook (``POST /whatsapp/webhook``); failures are written to
  the audit log (``reminder_delivery_failed``). No patient PII in
  logs — phones are masked.
- **DLT.** Outbound reminder traffic in India needs DLT-registered
  templates/headers (see README "Compliance (DLT / WhatsApp)").
  WhatsApp templates go through Meta approval; the SMS fallback
  needs the clinic's DLT template + header. Step 5 formalises the
  registration; Step 4 builds no path that skips it.
- **One sender per install (Step 4 limit).** The phone_number_id /
  access token come from the environment (one WhatsApp Business
  number for the whole install). Per-clinic senders are a Step 5
  item; the webhook therefore attributes delivery statuses and
  STOP replies to the default clinic. Documented in DV-41.
- **No real WhatsApp Business account exists yet:** sending is
  verified against a fake HTTP client in tests. A live number,
  template approval and real delivery are still untested.

Pricing note (plan figures): utility template ₹0.115/message,
marketing ₹0.8631/message (1 Oct 2026 rate card, +18% GST). This
module only ever sends the utility template.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime

import httpx

from .log import mask_phone

logger = logging.getLogger(__name__)

# -- the template (submit this text to Meta for approval) --------------
TEMPLATE_NAME_DEFAULT = "appointment_reminder"
TEMPLATE_LANGUAGE_DEFAULT = "en"
# Parameters, in order: {{1}} patient name, {{2}} clinic name,
# {{3}} doctor, {{4}} date/time (clinic-local, e.g. "Sat 15 Nov, 10:30 AM").
APPOINTMENT_REMINDER_TEMPLATE = (
    "Hello {{1}}, this is a reminder from {{2}}: your appointment "
    "with {{3}} is on {{4}}. Please arrive 10 minutes early. "
    "To cancel or reschedule, please call the clinic. "
    "Reply STOP to opt out of reminders."
)
TEMPLATE_CATEGORY = "utility"

WHATSAPP_API_BASE = "https://graph.facebook.com/v21.0"
# A WhatsApp message is a template (business-initiated) message;
# the 24h customer-service window is documented in the module
# docstring — it governs replies, not this send.
OPT_OUT_WORDS = {"stop", "unsubscribe", "opt out", "optout", "stop reminders"}


class NotConfiguredError(RuntimeError):
    """WhatsApp is not configured (phone_number_id / access token
    unset). Callers fall back to SMS — never to a fake send."""


def verify_meta_signature(raw_body: bytes, signature: str | None,
                          app_secret: str | None) -> bool:
    """Verify Meta's webhook signature: ``X-Hub-Signature-256`` is
    ``sha256=<hex HMAC-SHA256 of the raw body, keyed with the App
    Secret>``. False when the secret is unset, the header is missing
    or malformed, or the digest does not match."""
    if not app_secret or not signature:
        return False
    if not signature.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest("sha256=" + expected, signature)


def is_opt_out_text(text: str | None) -> bool:
    """True when a patient's reply opts them out of reminders."""
    if not text:
        return False
    return text.strip().lower() in OPT_OUT_WORDS


def is_opted_in(store, phone: str) -> bool:
    """The patient's WhatsApp opt-in flag (scoped store: the
    caller's clinic). A store without the flag (e.g. a store that
    predates Step 4) answers False — never message on a missing
    record. Default is *not* opted in: silence is not consent."""
    getter = getattr(store, "get_whatsapp_opt_in", None)
    if getter is None:
        return False
    try:
        return bool(getter(phone))
    except Exception:  # noqa: BLE001 - a broken opt-in read must fail safe
        logger.warning("whatsapp_optin_read_failed phone=%s",
                       mask_phone(phone))
        return False


def set_opt_in(store, phone: str, opted_in: bool) -> bool:
    """Record an opt-in / opt-out. Returns False when the store
    cannot record it (SQLite demo: in-memory only, see db.py)."""
    setter = getattr(store, "set_whatsapp_opt_in", None)
    if setter is None:
        return False
    try:
        setter(phone, opted_in)
        return True
    except Exception:  # noqa: BLE001 - record the failure, do not crash a call
        logger.warning("whatsapp_optin_write_failed phone=%s",
                       mask_phone(phone))
        return False


class WhatsAppClient:
    """Minimal Meta WhatsApp Cloud API client (direct REST via
    httpx — no SDK, so there is no extra dependency to audit).
    ``http_client`` is injectable (anything with ``.post(url,
    json=..., headers=..., timeout=...)``) so tests capture the exact
    payload without touching Meta's network."""

    def __init__(self, phone_number_id: str | None,
                 access_token: str | None,
                 template_name: str = TEMPLATE_NAME_DEFAULT,
                 template_language: str = TEMPLATE_LANGUAGE_DEFAULT,
                 http_client=None):
        if not phone_number_id or not access_token:
            raise NotConfiguredError(
                "WhatsApp is not configured: set "
                "WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_ACCESS_TOKEN "
                "(see README 'WhatsApp setup').")
        self.phone_number_id = phone_number_id
        self.access_token = access_token
        self.template_name = template_name
        self.template_language = template_language
        self._http = http_client or httpx

    @classmethod
    def from_settings(cls, settings, http_client=None) -> WhatsAppClient:
        """Client from the app settings, or NotConfiguredError."""
        return cls(settings.whatsapp.phone_number_id,
                   settings.whatsapp.access_token,
                   template_name=settings.whatsapp.template_name,
                   template_language=settings.whatsapp.template_language,
                   http_client=http_client)

    @classmethod
    def from_env(cls, http_client=None) -> WhatsAppClient:
        """Client from the environment directly (CLI / MCP use)."""
        import os

        return cls(os.getenv("WHATSAPP_PHONE_NUMBER_ID"),
                   os.getenv("WHATSAPP_ACCESS_TOKEN"),
                   template_name=os.getenv(
                       "WHATSAPP_TEMPLATE_NAME", TEMPLATE_NAME_DEFAULT),
                   template_language=os.getenv(
                       "WHATSAPP_TEMPLATE_LANGUAGE",
                       TEMPLATE_LANGUAGE_DEFAULT),
                   http_client=http_client)

    @property
    def configured(self) -> bool:
        return True

    def send_template(self, to: str, parameters: list[str]) -> str:
        """Send the appointment-reminder template to ``to`` (E.164 /
        digits). Returns Meta's message id (``wamid.…``). Raises on
        any HTTP error — the caller (the dispatcher) falls back to
        SMS on exactly this failure."""
        url = (f"{WHATSAPP_API_BASE}/{self.phone_number_id}/messages")
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": {
                "name": self.template_name,
                "language": {"code": self.template_language},
                "components": [{
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": p} for p in parameters
                    ],
                }],
            },
        }
        response = self._http.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {self.access_token}",
                     "Content-Type": "application/json"},
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        message_id = data["messages"][0]["id"]
        logger.info("whatsapp_sent phone=%s message_id=%s",
                    mask_phone(to), message_id)
        return message_id

    def send_appointment_reminder(self, appt, clinic_name: str) -> str:
        """The reminder for one appointment: template parameters in
        the order the template declares them."""
        from .slots import format_slot

        return self.send_template(appt.phone, [
            appt.patient_name,
            clinic_name,
            appt.doctor,
            format_slot(appt.start),
        ])


def build_whatsapp_client(settings, http_client=None):
    """Client from settings, or None when not configured (the
    dispatcher treats None as 'WhatsApp off, use SMS')."""
    try:
        return WhatsAppClient.from_settings(settings, http_client)
    except NotConfiguredError:
        return None


def handle_delivery_statuses(store, value: dict,
                             now: datetime | None = None) -> list[dict]:
    """Apply one ``value`` object from a Meta webhook ``statuses``
    entry: each status becomes an audit row on the default clinic
    (Step 4 limit — one sender per install, DV-41). Failures get
    ``reminder_delivery_failed``; sent/delivered/read get
    ``reminder_delivery_status``. Returns the audit details written,
    so tests can assert on them without reading the DB. Phones are
    masked; Meta message ids are not PII."""
    from .pgstore import PostgresStore

    results = []
    for status in value.get("statuses") or []:
        state = status.get("status", "")
        recipient = status.get("recipient_id", "")
        message_id = status.get("id", "")
        action = ("reminder_delivery_failed" if state == "failed"
                  else "reminder_delivery_status")
        details = {"channel": "whatsapp", "status": state,
                   "message_id": message_id,
                   "recipient": mask_phone(recipient)}
        if state == "failed":
            errors = status.get("errors") or []
            details["error"] = (
                errors[0].get("title", "") if errors else "")
        if isinstance(store, PostgresStore):
            store.log_audit(
                actor="whatsapp", action=action, entity_type="reminder",
                entity_id=message_id, details=details,
                clinic_id=store.clinic_id)
        else:
            logger.info("whatsapp_delivery status=%s phone=%s",
                        state, mask_phone(recipient))
        results.append(details)
    return results


def handle_incoming_messages(store, value: dict) -> list[dict]:
    """Apply incoming patient messages from a Meta webhook: a STOP
    (or equivalent) reply opts the sender out immediately. Other
    texts are logged (masked) and ignored — there is no chatbot
    reply path in Step 4. Returns the opt-outs applied."""
    applied = []
    for message in value.get("messages") or []:
        sender = message.get("from", "")
        text = (message.get("text") or {}).get("body", "")
        if not sender:
            continue
        if is_opt_out_text(text):
            set_opt_in(store, sender, False)
            logger.info("whatsapp_opt_out phone=%s", mask_phone(sender))
            applied.append({"phone": mask_phone(sender),
                            "opted_in": False})
    return applied
