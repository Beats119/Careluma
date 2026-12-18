"""SQLite storage. Two tables, plain sqlite3, no ORM:

- appointments: one row per booking (status: booked | cancelled).
- call_logs: one row per patient call, with the full transcript.

Timezone rule: datetimes are stored as UTC ISO strings in the
database and returned as clinic-local aware datetimes. A naive
datetime handed to the store is read as clinic-local time.

Conflict rule lives here too: two appointments for the SAME doctor may
never overlap. Different doctors at the same time is fine. The
check-and-insert runs inside one BEGIN IMMEDIATE transaction under a
lock, so two simultaneous bookings for the same slot cannot both
succeed — one of them gets a ConflictError.

If the database file cannot be opened (bad path, read-only directory),
the store falls back to an in-memory database and sets
``degraded = True`` instead of crashing the app: the receptionist
keeps answering calls, the dashboard shows a warning, and nothing is
persisted. Pass ``allow_fallback=False`` to fail loudly instead.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .log import mask_phone
from .timeutil import DEFAULT_TZ_NAME, ensure_aware, get_tz, to_utc

logger = logging.getLogger(__name__)


@dataclass
class Appointment:
    id: int
    patient_name: str
    phone: str
    doctor: str
    reason: str
    start: datetime  # aware, clinic-local
    end: datetime  # aware, clinic-local
    status: str  # "booked" | "cancelled"
    created_at: datetime  # aware, clinic-local
    reminder_sent: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "patient_name": self.patient_name,
            "phone": self.phone,
            "doctor": self.doctor,
            "reason": self.reason,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "status": self.status,
            "created_at": self.created_at.isoformat(),
            "reminder_sent": self.reminder_sent,
        }


class ConflictError(ValueError):
    """Raised when a booking overlaps an existing one for the same doctor."""


class DatabaseUnavailableError(RuntimeError):
    """Raised when the database file cannot be opened and no fallback
    is allowed."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    doctor TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked',
    created_at TEXT NOT NULL,
    reminder_sent INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS idempotency_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clinic_id INTEGER NOT NULL DEFAULT 1,
    key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (clinic_id, key)
);
CREATE INDEX IF NOT EXISTS ix_appointments_status_start
    ON appointments (status, start);
CREATE TABLE IF NOT EXISTS call_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller_phone TEXT NOT NULL DEFAULT '',
    transcript TEXT NOT NULL DEFAULT '[]',
    outcome TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_call_logs_created
    ON call_logs (created_at);
"""


class Store:
    """Thin wrapper around a SQLite database file."""

    def __init__(self, path: str | Path, tz: str = DEFAULT_TZ_NAME,
                 allow_fallback: bool = True):
        self.tz = get_tz(tz)
        self.path = Path(path)
        self.degraded = False
        self.degraded_reason = ""
        # One re-entrant lock guards the whole connection: SQLite
        # connections must not be used by two threads at once, not
        # even for reads — concurrent execute() calls on one
        # connection corrupt cursor state (a SELECT can return a
        # half-stepped row from another statement). Every method
        # below holds this lock for its whole database access.
        self._lock = threading.RLock()
        # WhatsApp opt-ins (Step 4): in-memory only on the SQLite
        # fallback — the demo has no opt-ins table, so an opt-in set
        # here does not survive a restart. Postgres persists them
        # (see PostgresStore). Default is not opted in.
        self._whatsapp_optins: dict[str, bool] = {}
        # DND blocklist + template registry (Step 5): same demo-only
        # in-memory treatment as the opt-ins above. Postgres is the
        # durable store. Default: nothing blocked; only the built-in
        # appointment_reminder template counts as approved.
        self._dnd_blocked: dict[str, str] = {}
        self._templates: dict[str, str] = {}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.path, check_same_thread=False,
                                          timeout=30)
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
            self._conn.commit()
        except (sqlite3.Error, OSError) as exc:
            if not allow_fallback:
                raise DatabaseUnavailableError(
                    f"Cannot open database at {self.path}: {exc}. "
                    "Check the path and that the directory is writable."
                ) from exc
            self.degraded = True
            self.degraded_reason = str(exc)
            logger.warning(
                "database_unavailable path=%s error=%s — running on an "
                "in-memory database; bookings will NOT be saved",
                self.path, exc)
            self._conn = sqlite3.connect(":memory:", check_same_thread=False,
                                         timeout=30)
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # -- idempotency keys (architecture v2 §5) -------------------------
    def get_idempotency(self, clinic_id: int, key: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT request_hash, status_code, response "
                "FROM idempotency_keys WHERE clinic_id = ? AND key = ?",
                (clinic_id, key)).fetchone()
            if row is None:
                return None
            return {"request_hash": row[0], "status_code": row[1],
                    "response": json.loads(row[2])}

    def save_idempotency(self, clinic_id: int, key: str,
                         request_hash: str, status_code: int,
                         response: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO idempotency_keys "
                "(clinic_id, key, request_hash, status_code, response, "
                " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (clinic_id, key, request_hash, status_code,
                 json.dumps(response),
                 datetime.now(UTC).isoformat()))
            self._conn.commit()

    # -- timezone conversion (DB boundary) -----------------------------
    def _utc_iso(self, dt: datetime) -> str:
        """Clinic-local (or any aware/naive) datetime -> UTC ISO string
        for storage."""
        return to_utc(dt, self.tz).isoformat()

    def _from_stored(self, value: str) -> datetime:
        """UTC ISO string from the DB -> aware clinic-local datetime."""
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:  # rows written before UTC storage
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(self.tz)

    # -- appointments -------------------------------------------------
    def create_appointment(
        self,
        patient_name: str,
        phone: str,
        doctor: str,
        reason: str,
        start: datetime,
        end: datetime,
    ) -> Appointment:
        if ensure_aware(start, self.tz) >= ensure_aware(end, self.tz):
            raise ValueError("Appointment start must be before its end.")
        start_utc = self._utc_iso(start)
        end_utc = self._utc_iso(end)
        with self._lock:
            # BEGIN IMMEDIATE takes the write lock up front, so the
            # overlap check and the insert are one atomic step: two
            # callers racing for the same slot cannot both succeed.
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                if self._overlaps_utc(doctor, start_utc, end_utc):
                    raise ConflictError(
                        f"{doctor} already has an appointment overlapping "
                        f"{ensure_aware(start, self.tz).strftime('%Y-%m-%d %H:%M')}."
                    )
                now = datetime.now(UTC).isoformat()
                cur = self._conn.execute(
                    "INSERT INTO appointments "
                    "(patient_name, phone, doctor, reason, start, end, "
                    " status, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'booked', ?)",
                    (patient_name, phone, doctor, reason,
                     start_utc, end_utc, now),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        appt = self.get_appointment(cur.lastrowid)  # type: ignore[arg-type]
        logger.info("booking_created id=%s doctor=%s start=%s phone=%s",
                    appt.id, doctor, start_utc, mask_phone(phone))
        return appt  # type: ignore[return-value]

    def get_appointment(self, appointment_id: int) -> Appointment | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM appointments WHERE id = ?", (appointment_id,)
            ).fetchone()
            return self._row_to_appointment(row) if row else None

    def list_appointments(
        self, status: str | None = None, doctor: str | None = None
    ) -> list[Appointment]:
        with self._lock:
            query = "SELECT * FROM appointments"
            clauses, params = [], []
            if status:
                clauses.append("status = ?")
                params.append(status)
            if doctor:
                clauses.append("doctor = ?")
                params.append(doctor)
            if clauses:
                query += " WHERE " + " AND ".join(clauses)
            query += " ORDER BY start"
            rows = self._conn.execute(query, params).fetchall()
            return [self._row_to_appointment(r) for r in rows]

    def find_by_phone(self, phone: str) -> list[Appointment]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM appointments WHERE phone = ? AND status = 'booked'"
                " ORDER BY start",
                (phone,),
            ).fetchall()
            return [self._row_to_appointment(r) for r in rows]

    def cancel_appointment(self, appointment_id: int) -> Appointment | None:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if appt is None or appt.status == "cancelled":
                return None
            self._conn.execute(
                "UPDATE appointments SET status = 'cancelled' WHERE id = ?",
                (appointment_id,),
            )
            self._conn.commit()
            logger.info("booking_cancelled id=%s doctor=%s start=%s",
                        appointment_id, appt.doctor,
                        self._utc_iso(appt.start))
            return self.get_appointment(appointment_id)

    def reschedule_appointment(
        self, appointment_id: int, new_start: datetime, new_end: datetime
    ) -> Appointment:
        appt = self.get_appointment(appointment_id)
        if appt is None:
            raise ValueError(f"No appointment with id {appointment_id}.")
        if appt.status == "cancelled":
            raise ValueError("Cannot reschedule a cancelled appointment.")
        new_start_utc = self._utc_iso(new_start)
        new_end_utc = self._utc_iso(new_end)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                if self._overlaps_utc(appt.doctor, new_start_utc, new_end_utc,
                                      exclude_id=appointment_id):
                    raise ConflictError(
                        f"{appt.doctor} already has an appointment "
                        f"overlapping "
                        f"{ensure_aware(new_start, self.tz).strftime('%Y-%m-%d %H:%M')}."
                    )
                self._conn.execute(
                    "UPDATE appointments SET start = ?, end = ?, "
                    "reminder_sent = 0 WHERE id = ?",
                    (new_start_utc, new_end_utc, appointment_id),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        logger.info("booking_rescheduled id=%s doctor=%s new_start=%s",
                    appointment_id, appt.doctor, new_start_utc)
        return self.get_appointment(appointment_id)  # type: ignore[return-value]

    def mark_reminder_sent(self, appointment_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE appointments SET reminder_sent = 1 WHERE id = ?",
                (appointment_id,),
            )
            self._conn.commit()

    # -- WhatsApp opt-ins (Step 4; in-memory, demo-only) ---------------
    def get_whatsapp_opt_in(self, phone: str) -> bool:
        """True only when an opt-in was recorded for this phone in
        this process. No record means not opted in."""
        with self._lock:
            return bool(self._whatsapp_optins.get(phone))

    def set_whatsapp_opt_in(self, phone: str, opted_in: bool) -> None:
        """Record an opt-in / opt-out for this process only — it
        does not survive a restart (Postgres is the durable store)."""
        with self._lock:
            self._whatsapp_optins[phone] = bool(opted_in)

    # -- DLT compliance (Step 5; in-memory, demo-only) ---------------
    def is_phone_blocked(self, phone: str) -> bool:
        """True when the number is on this process's blocklist."""
        with self._lock:
            return phone in self._dnd_blocked

    def block_phone(self, phone: str, reason: str = "") -> None:
        """Add a number to this process's blocklist."""
        with self._lock:
            self._dnd_blocked[phone] = reason

    def get_template_status(self, name: str) -> str | None:
        """The recorded status for one template, or None when it was
        never registered in this process — except the built-in
        appointment-reminder template, which counts as approved on
        this demo store without registration (DV-52/DV-55: the
        SQLite fallback has no durable registry, so it is demo-open
        for the one template the product sends; any other name still
        needs an explicit approval. Postgres stays fail-closed)."""
        with self._lock:
            if name not in self._templates:
                from .compliance import APPOINTMENT_REMINDER_TEMPLATE
                if name == APPOINTMENT_REMINDER_TEMPLATE:
                    return "approved"
            return self._templates.get(name)

    def register_template(self, name: str, category: str = "utility",
                          status: str = "pending") -> None:
        """Register (or update) one template's status, this process
        only. ``category`` is recorded for API symmetry with the
        Postgres store; the demo registry keys on status alone."""
        if status not in ("pending", "approved", "rejected"):
            raise ValueError(
                f"template status must be pending/approved/rejected, "
                f"got {status!r}.")
        with self._lock:
            self._templates[name] = status

    def _overlaps(
        self, doctor: str, start: datetime, end: datetime,
        exclude_id: int | None = None,
    ) -> bool:
        """True if a booked appointment for this doctor overlaps [start, end).

        Accepts naive or aware datetimes; comparison is done in UTC so
        the same instant written in different zones still conflicts.
        """
        return self._overlaps_utc(doctor, self._utc_iso(start),
                                  self._utc_iso(end), exclude_id)

    def _overlaps_utc(
        self, doctor: str, start_utc: str, end_utc: str,
        exclude_id: int | None = None,
    ) -> bool:
        query = (
            "SELECT COUNT(*) FROM appointments WHERE doctor = ?"
            " AND status = 'booked' AND start < ? AND end > ?"
        )
        params: list = [doctor, end_utc, start_utc]
        if exclude_id is not None:
            query += " AND id != ?"
            params.append(exclude_id)
        with self._lock:
            count = self._conn.execute(query, params).fetchone()[0]
        return count > 0

    # -- call logs ----------------------------------------------------
    def log_call(
        self, caller_phone: str, transcript: list[dict], outcome: str
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO call_logs (caller_phone, transcript, outcome, created_at)"
                " VALUES (?, ?, ?, ?)",
                (caller_phone, json.dumps(transcript), outcome,
                 datetime.now(UTC).isoformat()),
            )
            self._conn.commit()
            return cur.lastrowid

    def list_call_logs(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM call_logs ORDER BY id DESC"
            ).fetchall()
        return [
            {
                "id": r["id"],
                "caller_phone": r["caller_phone"],
                "transcript": json.loads(r["transcript"]),
                "outcome": r["outcome"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def purge_call_logs(self, cutoff: datetime,
                        dry_run: bool = True) -> int:
        """Retention purge (see receptionist/retention.py): count —
        or, when ``dry_run`` is False, delete — call logs created
        strictly before ``cutoff``. Timestamps are parsed rather
        than string-compared, so legacy naive rows are read as UTC
        (the same rule as _from_stored). Returns the matched count;
        on execute that is also the deleted count."""
        cutoff_utc = to_utc(cutoff, self.tz)
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, created_at FROM call_logs").fetchall()
            expired = []
            for row in rows:
                created = datetime.fromisoformat(row["created_at"])
                if created.tzinfo is None:
                    created = created.replace(tzinfo=UTC)
                if created < cutoff_utc:
                    expired.append(row["id"])
            if expired and not dry_run:
                self._conn.executemany(
                    "DELETE FROM call_logs WHERE id = ?",
                    [(call_id,) for call_id in expired])
                self._conn.commit()
                logger.info("call_logs_purged deleted=%s cutoff=%s",
                            len(expired), cutoff_utc.isoformat())
            return len(expired)

    def _row_to_appointment(self, row: sqlite3.Row) -> Appointment:
        return Appointment(
            id=row["id"],
            patient_name=row["patient_name"],
            phone=row["phone"],
            doctor=row["doctor"],
            reason=row["reason"],
            start=self._from_stored(row["start"]),
            end=self._from_stored(row["end"]),
            status=row["status"],
            created_at=self._from_stored(row["created_at"]),
            reminder_sent=bool(row["reminder_sent"]),
        )
