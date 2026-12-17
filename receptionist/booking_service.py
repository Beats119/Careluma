"""Booking service: the one place that knows the booking rules.

Both the HTTP API (:mod:`receptionist.app`) and the MCP tools
(:mod:`receptionist.mcp_server`) call these functions, so a booking
made by voice, by MCP or by the dashboard is validated the same way
and audited the same way. Nothing here knows about HTTP or MCP —
it raises :class:`ValueError` / :class:`ConflictError` and the
caller translates that into its own error shape.

The rules (same as the API has always enforced):
- doctor must be one of the clinic's doctors (the ClinicConfig
  passed in — since Step 3 (DV-9) the API/MCP/voice callers pass
  the requesting tenant's stored DB config, not config.yaml);
- start must be in the future, on a working day, inside clinic hours;
- a double-booking is a conflict (the store enforces it atomically).
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from .config import ClinicConfig
from .db import Appointment
from .log import mask_phone
from .slots import format_slot, next_available
from .timeutil import ensure_aware, now_in

logger = logging.getLogger(__name__)


def validate_doctor(clinic: ClinicConfig, doctor: str) -> None:
    """Raise ValueError when the doctor is not one of the clinic's."""
    if doctor not in clinic.doctor_names():
        raise ValueError(
            f"unknown doctor {doctor!r}; known doctors: "
            f"{', '.join(clinic.doctor_names())}.")


def validate_booking_time(clinic: ClinicConfig, start: datetime,
                          slot_minutes: int) -> None:
    """Business rules for a requested start time; ValueError when
    broken (past, closed day, outside clinic hours)."""
    now = now_in(clinic.timezone)
    if start < now:
        raise ValueError(f"start {start.isoformat()} is in the past.")
    if start.date().weekday() not in clinic.working_days:
        raise ValueError(f"clinic is closed on {start.strftime('%A')}s.")
    work_start = time(*map(int, clinic.work_start.split(":")))
    work_end = time(*map(int, clinic.work_end.split(":")))
    end = start + timedelta(minutes=slot_minutes)
    if start.time() < work_start or end.time() > work_end:
        raise ValueError(
            f"requested time is outside clinic hours "
            f"({clinic.work_start}-{clinic.work_end}).")


def validate_booking(clinic: ClinicConfig, doctor: str, start: datetime,
                     slot_minutes: int) -> None:
    """Doctor + time rules together."""
    validate_doctor(clinic, doctor)
    validate_booking_time(clinic, start, slot_minutes)


def list_free_slots(store, clinic: ClinicConfig, doctor: str,
                    day: datetime, limit: int = 5) -> list[datetime]:
    """Free slots for ``doctor`` on ``day`` (clinic-local date),
    earliest first. ``day`` may be a date or a datetime; only its
    date is used. Empty when the clinic is closed that day or the
    doctor is unknown (ValueError for an unknown doctor — the caller
    should surface that, not an empty list)."""
    validate_doctor(clinic, doctor)
    day_date = day.date() if isinstance(day, datetime) else day
    if day_date.weekday() not in clinic.working_days:
        return []
    start_from = ensure_aware(
        datetime.combine(day_date, time(*map(int, clinic.work_start.split(":")))),
        clinic.timezone)
    # next_available returns up to 5 slots; days_ahead=1 keeps it to
    # the requested day, and the slice enforces the caller's limit.
    return next_available(clinic, store, doctor,
                          start_from=start_from, days_ahead=1)[:limit]


def book_appointment(store, clinic: ClinicConfig, patient_name: str,
                     phone: str, doctor: str, reason: str,
                     start: datetime, actor: str = "system") -> Appointment:
    """Validate + create. ``actor`` is the audit identity
    (e.g. ``mcp:owner@clinic.in``); the store writes the audit row."""
    start = ensure_aware(start, clinic.timezone)
    validate_booking(clinic, doctor, start, clinic.slot_minutes)
    end = start + timedelta(minutes=clinic.slot_minutes)
    appt = _create(store, patient_name, phone, doctor, reason, start,
                   end, actor)
    logger.info("booking_service_booked id=%s doctor=%s start=%s phone=%s",
                appt.id, doctor, start.isoformat(), mask_phone(phone))
    return appt


def _create(store, patient_name, phone, doctor, reason, start, end,
            actor) -> Appointment:
    """Create with an audit actor on Postgres; the SQLite fallback
    store has no audit trail (DV-8) and no ``actor`` parameter, so
    it is called without one."""
    from .pgstore import PostgresStore

    if isinstance(store, PostgresStore):
        return store.create_appointment(
            patient_name, phone, doctor, reason, start, end, actor=actor)
    return store.create_appointment(
        patient_name, phone, doctor, reason, start, end)


def _reschedule(store, appointment_id, new_start, new_end,
                actor) -> Appointment:
    from .pgstore import PostgresStore

    if isinstance(store, PostgresStore):
        return store.reschedule_appointment(
            appointment_id, new_start, new_end, actor=actor)
    return store.reschedule_appointment(appointment_id, new_start, new_end)


def _cancel(store, appointment_id, actor) -> Appointment | None:
    from .pgstore import PostgresStore

    if isinstance(store, PostgresStore):
        return store.cancel_appointment(appointment_id, actor=actor)
    return store.cancel_appointment(appointment_id)


def reschedule_appointment(store, appointment_id: int, new_start: datetime,
                           clinic: ClinicConfig,
                           actor: str = "system") -> Appointment:
    """Move a booking. The new time goes through the same time rules
    as a fresh booking (the doctor is the appointment's own)."""
    new_start = ensure_aware(new_start, clinic.timezone)
    validate_booking_time(clinic, new_start, clinic.slot_minutes)
    appt = store.get_appointment(appointment_id)
    if appt is None:
        raise ValueError(f"No appointment with id {appointment_id}.")
    end = new_start + timedelta(minutes=clinic.slot_minutes)
    return _reschedule(store, appointment_id, new_start, end, actor)


def cancel_appointment(store, appointment_id: int,
                       actor: str = "system") -> Appointment | None:
    """Cancel a booking. Returns None when there is nothing to cancel
    (unknown id or already cancelled) — the caller turns that into
    its own not-found error."""
    return _cancel(store, appointment_id, actor)


def list_appointments(store, status: str | None = None,
                      doctor: str | None = None) -> list[Appointment]:
    return store.list_appointments(status=status, doctor=doctor)


def appointment_summary(appt: Appointment) -> dict:
    """The shape MCP tools and the API return for one booking."""
    return {
        "id": appt.id,
        "patient_name": appt.patient_name,
        "phone": appt.phone,
        "doctor": appt.doctor,
        "reason": appt.reason,
        "start": appt.start.isoformat(),
        "end": appt.end.isoformat(),
        "status": appt.status,
        "slot": format_slot(appt.start),
    }
