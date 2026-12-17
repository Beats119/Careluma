"""Appointment reminders.

`due_reminders()` finds booked appointments starting within the next
`lead_hours` that have not been reminded yet. `send_due_reminders()`
sends each one and marks it sent, so a patient is never reminded
twice for the same appointment.

Dispatch order (Step 4): **WhatsApp first** (Meta WhatsApp Cloud API
template, only when configured *and* the patient opted in), then
**SMS fallback** (the existing Twilio sender; MSG91 is a documented
future option, not a second sender built here), then log clearly
which channel was used per reminder. The existing SMS stub still
backs the offline demo: with no WhatsApp configured and no Twilio
credentials, reminders print as stub SMS exactly as before.

Run it on a schedule (e.g. cron, every hour) — see README.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .db import Appointment, Store
from .log import mask_phone
from .slots import format_slot
from .sms import SmsSender
from .timeutil import DEFAULT_TZ_NAME, ensure_aware, now_in

logger = logging.getLogger(__name__)


@dataclass
class ReminderResult:
    """One reminder attempt: which appointment, which channel
    actually carried it, and whether anything was delivered.
    ``channel`` is "whatsapp" | "sms" | "failed" (both channels
    failed) | "dry_run" (listed, not sent)."""

    appointment: Appointment
    channel: str
    ok: bool
    error: str = ""


def due_reminders(store: Store, lead_hours: int = 24,
                  now: datetime | None = None,
                  tz: ZoneInfo | str = DEFAULT_TZ_NAME) -> list[Appointment]:
    """Booked, un-reminded appointments starting within lead_hours."""
    now = ensure_aware(now, tz) if now else now_in(tz)
    horizon = now + timedelta(hours=lead_hours)
    due = []
    for appt in store.list_appointments(status="booked"):
        if not appt.reminder_sent and now <= appt.start <= horizon:
            due.append(appt)
    return due


def reminder_text(appt: Appointment, clinic_name: str) -> str:
    return (
        f"Reminder from {clinic_name}: your appointment with "
        f"{appt.doctor} is on {format_slot(appt.start)}. "
        "Please arrive 10 minutes early. To cancel or reschedule, "
        "call us back."
    )


def _audit(store, action: str, appt: Appointment, details: dict,
           clinic_id: int | None = None, actor: str = "reminders") -> None:
    """An audit row when the store has an audit trail (Postgres);
    a log line otherwise (SQLite fallback)."""
    log_audit = getattr(store, "log_audit", None)
    if callable(log_audit):
        log_audit(actor=actor, action=action,
                  entity_type="appointment", entity_id=str(appt.id),
                  details=details,
                  clinic_id=clinic_id if clinic_id is not None
                  else getattr(store, "clinic_id", None))
    else:
        logger.info("reminder_audit action=%s id=%s channel=%s",
                    action, appt.id, details.get("channel", ""))


def dispatch_reminder(store: Store, appt: Appointment, clinic_name: str,
                      sms_sender: SmsSender,
                      whatsapp_client=None,
                      actor: str = "reminders",
                      enforce_window: bool = False,
                      window_start: str = "09:00",
                      window_end: str = "21:00",
                      window_tz: str = "Asia/Kolkata",
                      now: datetime | None = None) -> ReminderResult:
    """Send one reminder, WhatsApp first, SMS on fallback. Returns
    which channel carried it. Only a delivered reminder is marked
    sent; when both channels fail the appointment stays un-reminded
    (the next run retries it) and the failure is audited.

    Step 5 compliance gates (see receptionist/compliance.py), in
    order — each is a refusal, never a send:
    1. **DND/blocklist**: a blocked number is never messaged on any
       channel (audit ``reminder_blocked_dnd``, channel ``blocked``).
    2. **Sending window** (only when ``enforce_window`` is True —
       transactional reminders are exempt by default): outside
       09:00–21:00 IST the reminder is deferred (audit
       ``reminder_deferred_window``, channel ``deferred``).
    3. **Template registry**: WhatsApp is attempted only when the
       template is approved; otherwise it falls back to SMS exactly
       as if WhatsApp were unconfigured."""
    from . import compliance
    from .metrics import REMINDER_SENDS
    from .whatsapp import is_opted_in

    clinic_id = getattr(store, "clinic_id", None)
    if compliance.is_blocked(store, appt.phone):
        _audit(store, "reminder_blocked_dnd", appt,
               {"channel": "blocked",
                "reason": "number is on the DND/blocklist"},
               clinic_id, actor=actor)
        logger.info("reminder_blocked_dnd id=%s phone=%s", appt.id,
                    mask_phone(appt.phone))
        REMINDER_SENDS.labels(channel="blocked").inc()
        return ReminderResult(appt, "blocked", False,
                              error="number is on the DND/blocklist")
    if enforce_window and not compliance.is_within_sending_window(
            now, window_tz, window_start, window_end):
        reason = compliance.window_reason(
            now, window_tz, window_start, window_end)
        _audit(store, "reminder_deferred_window", appt,
               {"channel": "deferred", "reason": reason},
               clinic_id, actor=actor)
        logger.info("reminder_deferred_window id=%s phone=%s reason=%s",
                    appt.id, mask_phone(appt.phone), reason)
        REMINDER_SENDS.labels(channel="deferred").inc()
        return ReminderResult(appt, "deferred", False, error=reason)
    if (whatsapp_client is not None and is_opted_in(store, appt.phone)
            and compliance.is_template_approved(
                store, whatsapp_client.template_name)):
        try:
            message_id = whatsapp_client.send_appointment_reminder(
                appt, clinic_name)
            store.mark_reminder_sent(appt.id)
            _audit(store, "reminder_sent", appt,
                   {"channel": "whatsapp", "message_id": message_id},
                   clinic_id, actor=actor)
            logger.info("reminder_sent id=%s channel=whatsapp phone=%s",
                        appt.id, mask_phone(appt.phone))
            REMINDER_SENDS.labels(channel="whatsapp").inc()
            return ReminderResult(appt, "whatsapp", True)
        except Exception as exc:  # noqa: BLE001 - any WhatsApp failure falls back to SMS
            logger.warning(
                "reminder_whatsapp_failed id=%s phone=%s error=%s "
                "— falling back to SMS", appt.id,
                mask_phone(appt.phone), exc)
    elif whatsapp_client is not None and is_opted_in(store, appt.phone):
        # Opted in, but the template is not approved: WhatsApp is
        # not attempted at all (an unapproved template must never
        # be sent) — SMS carries the reminder instead.
        logger.info("reminder_whatsapp_template_unapproved id=%s "
                    "template=%s — falling back to SMS", appt.id,
                    whatsapp_client.template_name)
    try:
        sms_sender.send(appt.phone, reminder_text(appt, clinic_name))
    except Exception as exc:  # noqa: BLE001 - a failed SMS is reported, not raised
        _audit(store, "reminder_failed", appt,
               {"channel": "sms", "error": str(exc)}, clinic_id,
               actor=actor)
        logger.warning("reminder_failed id=%s channel=sms phone=%s "
                       "error=%s", appt.id, mask_phone(appt.phone), exc)
        REMINDER_SENDS.labels(channel="failed").inc()
        return ReminderResult(appt, "failed", False, error=str(exc))
    store.mark_reminder_sent(appt.id)
    _audit(store, "reminder_sent", appt, {"channel": "sms"}, clinic_id,
           actor=actor)
    logger.info("reminder_sent id=%s channel=sms phone=%s",
                appt.id, mask_phone(appt.phone))
    REMINDER_SENDS.labels(channel="sms").inc()
    return ReminderResult(appt, "sms", True)


def send_due_reminders(
    store: Store, sender: SmsSender, clinic_name: str,
    lead_hours: int = 24, now: datetime | None = None,
    dry_run: bool = False,
    tz: ZoneInfo | str = DEFAULT_TZ_NAME,
    whatsapp_client=None,
    enforce_window: bool = False,
    window_start: str = "09:00",
    window_end: str = "21:00",
    window_tz: str = "Asia/Kolkata",
) -> list[Appointment]:
    """Send reminders for everything due. With dry_run=True, list only.
    ``whatsapp_client`` (a WhatsAppClient, or None) is tried first
    per reminder when the patient opted in; SMS is the fallback.
    Returns the due appointments (unchanged contract)."""
    due = due_reminders(store, lead_hours, now, tz)
    for appt in due:
        if not dry_run:
            dispatch_reminder(store, appt, clinic_name, sender,
                              whatsapp_client,
                              enforce_window=enforce_window,
                              window_start=window_start,
                              window_end=window_end, window_tz=window_tz,
                              now=now)
        else:
            logger.info("reminder_due_dry_run id=%s phone=%s start=%s",
                        appt.id, mask_phone(appt.phone),
                        appt.start.isoformat())
    return due


def send_due_reminders_detailed(
    store: Store, sender: SmsSender, clinic_name: str,
    lead_hours: int = 24, now: datetime | None = None,
    dry_run: bool = False,
    tz: ZoneInfo | str = DEFAULT_TZ_NAME,
    whatsapp_client=None,
    enforce_window: bool = False,
    window_start: str = "09:00",
    window_end: str = "21:00",
    window_tz: str = "Asia/Kolkata",
) -> list[ReminderResult]:
    """Like :func:`send_due_reminders`, but returns one
    :class:`ReminderResult` per due appointment, so the CLI (and
    tests) can report exactly which channel carried each reminder."""
    due = due_reminders(store, lead_hours, now, tz)
    results = []
    for appt in due:
        if dry_run:
            logger.info("reminder_due_dry_run id=%s phone=%s start=%s",
                        appt.id, mask_phone(appt.phone),
                        appt.start.isoformat())
            results.append(ReminderResult(appt, "dry_run", False))
        else:
            results.append(dispatch_reminder(
                store, appt, clinic_name, sender, whatsapp_client,
                enforce_window=enforce_window, window_start=window_start,
                window_end=window_end, window_tz=window_tz, now=now))
    return results
