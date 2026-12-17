"""DLT / TRAI compliance helpers (Step 5).

India outbound-reminder rules, from the research report §4 and TRAI
TCCCPR 2018:

- **DLT registration (Principal Entity)** is mandatory for commercial
  SMS/voice: register on a carrier DLT portal (PAN/GST/KYC, 2–4
  business days), link the Registered Telemarketer ID, get headers
  and templates approved. Registration itself is an operator step —
  this module is the *code* side: the checks a send must pass.
- **Number series:** promotional/outbound AI calls use the 140
  series; service/transactional calls use 1600/1601; standard
  10-digit numbers are prohibited for automated/promotional calling.
- **Sending window 09:00–21:00** binds *promotional* traffic.
  Appointment reminders are 1:1 *transactional/service* traffic, so
  the window does not legally bind them — but a clinic may still
  want it enforced (patients do not want 2am reminders). The window
  is therefore a **configurable guard** (``ComplianceConfig.
  enforce_sending_window``, default False — the correct default for
  transactional reminders) with the 09:00–21:00 IST window as the
  default range. When enforced, an out-of-window reminder is
  deferred (never sent, never marked sent, audit row
  ``reminder_deferred_window``) and retried by the next run.
- **DND / blocklist:** a number on the blocklist is never messaged
  on any channel. The dispatcher checks it before WhatsApp *and*
  SMS; a blocked attempt writes ``reminder_blocked_dnd`` and is
  never marked sent.
- **Template registry:** only an approved template may be sent on
  WhatsApp. The registry lives in Postgres (``message_templates``);
  on the SQLite demo fallback there is no durable registry, so the
  built-in ``appointment_reminder`` template is treated as approved
  there and any other name is not — the demo path is documented as
  such in ``docs/compliance-dlt.md`` (DV-55).

Retention (DPDP-conscious, see docs/compliance-dlt.md): call
recordings/transcripts 90 days, reminder audit 1 year, billing
events 8 years (GST), audit log 1 year. Call-log retention is
enforced by the owner-triggered purge in
:mod:`receptionist.retention` (dry-run by default, audited); the
other periods remain policy the operator schedules against.
"""

from __future__ import annotations

import logging
from datetime import datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

from .log import mask_phone

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_START = "09:00"
DEFAULT_WINDOW_END = "21:00"
DEFAULT_TZ = "Asia/Kolkata"
# The one template this product ever sends. Its full text lives in
# receptionist/whatsapp.py (APPOINTMENT_REMINDER_TEMPLATE).
APPOINTMENT_REMINDER_TEMPLATE = "appointment_reminder"

# Retention policy (days) — see docs/compliance-dlt.md. Call
# transcripts are purgeable via receptionist/retention.py; the rest
# is policy only (no purge job deletes them yet, DV-58).
RETENTION_DAYS = {
    "call_transcripts": 90,
    "call_recordings": 90,
    "reminder_audit": 365,
    "audit_log": 365,
    "billing_events": 2920,  # 8 years — GST record-keeping
    "dnd_blocklist": None,  # never auto-purge: a block must outlive retention
}


def parse_hhmm(value: str) -> dtime:
    """``"09:00"`` -> ``time(9, 0)``; ValueError on anything else."""
    hour, minute = value.split(":")
    parsed = dtime(int(hour), int(minute))
    if not (0 <= parsed.hour <= 23 and 0 <= parsed.minute <= 59):
        raise ValueError(f"not a valid HH:MM time: {value!r}")
    return parsed


def is_within_sending_window(now: datetime | None = None,
                             tz: str | ZoneInfo = DEFAULT_TZ,
                             start: str = DEFAULT_WINDOW_START,
                             end: str = DEFAULT_WINDOW_END) -> bool:
    """True when ``now`` (default: now, in ``tz``) falls inside the
    [start, end) sending window. Naive ``now`` is read as ``tz`` —
    never as the server's local time."""
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(str(tz))
    moment = now if now is not None else datetime.now(zone)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    moment = moment.astimezone(zone)
    start_t, end_t = parse_hhmm(start), parse_hhmm(end)
    current = moment.time().replace(second=0, microsecond=0)
    if start_t <= end_t:
        return start_t <= current < end_t
    # Overnight window (e.g. 21:00–09:00) — not the default, but
    # supported so a clinic can configure one without a code change.
    return current >= start_t or current < end_t


def window_reason(now: datetime | None = None,
                  tz: str | ZoneInfo = DEFAULT_TZ,
                  start: str = DEFAULT_WINDOW_START,
                  end: str = DEFAULT_WINDOW_END) -> str:
    """Human-readable reason for a deferral (log/audit text)."""
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(str(tz))
    moment = now if now is not None else datetime.now(zone)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    moment = moment.astimezone(zone)
    return (f"outside sending window {start}–{end} "
            f"{zone.key} (now {moment.strftime('%H:%M')})")


# -- DND / blocklist ----------------------------------------------------
# Duck-typed over the store: PostgresStore and the SQLite Store both
# expose is_phone_blocked / block_phone (in-memory on SQLite, table
# on Postgres). A store without those methods answers "not blocked"
# rather than crashing a reminder run — the dispatcher logs the gap.

def is_blocked(store, phone: str) -> bool:
    """True when the number is on the clinic's DND/blocklist."""
    checker = getattr(store, "is_phone_blocked", None)
    if checker is None:
        return False
    try:
        return bool(checker(phone))
    except Exception:  # noqa: BLE001 - a broken blocklist read fails safe: block
        logger.warning("dnd_blocklist_read_failed phone=%s",
                       mask_phone(phone))
        return True


def block_phone(store, phone: str, reason: str = "") -> bool:
    """Add a number to the clinic's blocklist. Returns False when
    the store cannot record it."""
    setter = getattr(store, "block_phone", None)
    if setter is None:
        return False
    try:
        setter(phone, reason)
        return True
    except Exception:  # noqa: BLE001 - record, do not crash the caller
        logger.warning("dnd_blocklist_write_failed phone=%s",
                       mask_phone(phone))
        return False


# -- template registry ---------------------------------------------------

def is_template_approved(store, template_name: str) -> bool:
    """True only when the named template is registered *approved*
    for this clinic. Postgres: the ``message_templates`` table is
    authoritative — no row, or a pending/rejected row, means not
    approved. SQLite demo fallback: no durable registry exists, so
    only the built-in appointment-reminder template counts as
    approved (documented demo-mode gap, DV-55)."""
    getter = getattr(store, "get_template_status", None)
    if getter is None:
        return template_name == APPOINTMENT_REMINDER_TEMPLATE
    try:
        return getter(template_name) == "approved"
    except Exception:  # noqa: BLE001 - a broken registry read fails closed
        logger.warning("template_registry_read_failed template=%s",
                       template_name)
        return False


def register_template(store, name: str, category: str = "utility",
                      status: str = "pending") -> bool:
    """Register (or re-register) a template. Returns False when the
    store has no registry (SQLite demo fallback)."""
    setter = getattr(store, "register_template", None)
    if setter is None:
        return False
    try:
        setter(name, category, status)
        return True
    except Exception:  # noqa: BLE001 - record, do not crash the caller
        logger.warning("template_registry_write_failed template=%s", name)
        return False


def can_message(store, phone: str, template_name: str,
                channel: str = "whatsapp") -> tuple[bool, str]:
    """The combined pre-send gate for one outbound message:
    (allowed, reason). Blocklist first (all channels), then the
    template registry (WhatsApp only — SMS uses the DLT template
    registered with the SMS provider, tracked in the same registry
    under its own name when the clinic records it)."""
    if is_blocked(store, phone):
        return False, "number is on the DND/blocklist"
    if channel == "whatsapp" and not is_template_approved(
            store, template_name):
        return False, f"template {template_name!r} is not approved"
    return True, ""
