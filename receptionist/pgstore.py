"""Postgres-backed store (Step 1): the same interface as the SQLite
:class:`receptionist.db.Store`, on SQLAlchemy 2 + PostgreSQL 16/17.

Differences that matter:

- **Multi-clinic.** Every method is scoped to ``clinic_id`` twice:
  an explicit ``clinic_id = ?`` filter in every query (primary
  defence) and Postgres Row-Level Security driven by the session's
  ``app.current_clinic_id`` setting (defence in depth; see
  :mod:`receptionist.models`). A caller that forgets the filter still
  cannot see another clinic's rows when connected as the restricted
  app role.
- **Double-booking race.** The overlap check and the insert run in
  one transaction behind ``pg_advisory_xact_lock`` keyed on
  ``clinic_id + doctor``. Two concurrent bookings for the same
  doctor serialise on that lock, so the check-then-insert cannot
  race — the classic phantom (both see zero overlaps, both insert)
  is closed without any Postgres extension. The bundled local
  Postgres ships no ``btree_gist``, so an exclusion constraint was
  *not* used; see ``docs/decisions.md`` DV-5.
- **Audit.** Booking create/cancel/reschedule and login events write
  append-only rows to ``audit_log`` (no UPDATE/DELETE policy exists).
  Audit rows carry ids, doctor and times only — never a full phone
  number or a transcript.
- **Timezone rule (unchanged):** UTC timestamptz in the DB,
  clinic-local datetimes at the boundary.

This store is Postgres-only: constructing it on a SQLite URL raises
a clear error. The SQLite :class:`receptionist.db.Store` stays as
the zero-account fallback; see :mod:`receptionist.store_factory`.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from .auth import AuthStore
from .config import ClinicConfig, Doctor, Settings
from .db import Appointment, ConflictError
from .log import mask_phone
from .models import (
    AppointmentRow,
    AuditLogRow,
    Base,
    BillingEventRow,
    CallLogRow,
    Clinic,
    DndBlocklistRow,
    IdempotencyKeyRow,
    MessageTemplateRow,
    WhatsAppOptInRow,
    apply_postgres_ddl,
)
from .timeutil import DEFAULT_TZ_NAME, ensure_aware, get_tz, to_utc

logger = logging.getLogger(__name__)


def _advisory_key(clinic_id: int, doctor: str) -> str:
    return f"appt:{clinic_id}:{doctor}"


def clinic_row_to_config(row: Clinic) -> ClinicConfig:
    """The tenant's stored config as a :class:`ClinicConfig` — the
    object booking validation runs against (Step 3, DV-9)."""
    doctors = []
    for entry in row.doctors or []:
        doctors.append(entry if isinstance(entry, Doctor)
                       else Doctor.model_validate(entry))
    return ClinicConfig(
        name=row.name, phone=row.phone, address=row.address,
        hours=row.hours, consultation_fee=row.consultation_fee,
        doctors=doctors, services=list(row.services or []),
        slot_minutes=row.slot_minutes, work_start=row.work_start,
        work_end=row.work_end, working_days=list(row.working_days or []),
        timezone=row.timezone)


def clinic_row_to_settings(row: Clinic) -> dict:
    """Full settings payload for GET /api/clinic/settings: the
    tenant config plus the stored subscription state. The status is
    honest about Step 4: ``not_configured`` until Razorpay is wired
    and a real subscription exists — never a faked 'paid'. The
    status fields are read-only here: only verified Razorpay
    webhooks mutate them (see receptionist/billing.py)."""
    data = clinic_row_to_config(row).model_dump()
    data["clinic_id"] = row.id
    data["plivo_number"] = row.plivo_number
    data["subscription_active"] = bool(row.subscription_active)
    data["subscription_status"] = (
        row.subscription_status or
        ("active" if row.subscription_active else "not_configured"))
    data["subscription_id"] = row.subscription_id
    data["current_period_end"] = (
        row.current_period_end.isoformat()
        if row.current_period_end is not None else None)
    data["grace_until"] = (
        row.grace_until.isoformat() if row.grace_until is not None
        else None)
    data["past_due_since"] = (
        row.past_due_since.isoformat() if row.past_due_since is not None
        else None)
    return data


class PostgresStore:
    """SQLAlchemy store for one clinic (``clinic_id``). One fresh
    session per operation, so concurrent threads never share state."""

    def __init__(self, database_url: str, tz: str = DEFAULT_TZ_NAME,
                 clinic_id: int = 1):
        if not database_url.startswith("postgresql"):
            raise ValueError(
                "PostgresStore needs a postgresql:// URL, got "
                f"{database_url.split(':')[0]!r} — use the SQLite Store "
                "fallback (DATABASE_URL unset) instead.")
        self.database_url = database_url
        self.tz = get_tz(tz)
        self.clinic_id = clinic_id
        self.degraded = False
        self.degraded_reason = ""
        self.engine = create_engine(database_url, pool_size=5,
                                    max_overflow=10, pool_pre_ping=True)
        self._sessions = sessionmaker(bind=self.engine,
                                      expire_on_commit=False)
        self.auth = AuthStore(self.engine, self._sessions)

    # -- schema -------------------------------------------------------
    def ensure_schema(self) -> None:
        """Create tables (idempotent) and apply the RLS DDL. The
        Alembic migration is the canonical copy of this DDL for
        production deploys; this method is for tests, the CLI and
        first-run setup, and applies exactly the same statements.
        ``create_all`` does not add columns to tables that already
        exist, so a database created in Step 3 gets the Step 4
        columns via idempotent ADD COLUMN IF NOT EXISTS here (the
        same columns the 0002 migration adds)."""
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            apply_postgres_ddl(conn)
            for ddl in (
                ("ALTER TABLE clinics ADD COLUMN IF NOT EXISTS "
                 "subscription_status VARCHAR(20) NOT NULL "
                 "DEFAULT 'not_configured'"),
                ("ALTER TABLE clinics ADD COLUMN IF NOT EXISTS "
                 "subscription_id VARCHAR(100)"),
                ("ALTER TABLE clinics ADD COLUMN IF NOT EXISTS "
                 "razorpay_customer_id VARCHAR(100)"),
                ("ALTER TABLE clinics ADD COLUMN IF NOT EXISTS "
                 "current_period_end TIMESTAMPTZ"),
                ("ALTER TABLE clinics ADD COLUMN IF NOT EXISTS "
                 "past_due_since TIMESTAMPTZ"),
                ("ALTER TABLE clinics ADD COLUMN IF NOT EXISTS "
                 "grace_until TIMESTAMPTZ"),
            ):
                conn.exec_driver_sql(ddl)

    def close(self) -> None:
        self.engine.dispose()

    def for_clinic(self, clinic_id: int) -> PostgresStore:
        """A view of the same database scoped to another clinic.
        Shares the engine/session factory; only ``clinic_id``
        differs. Endpoints use this per request — the shared store
        object itself is never mutated, so concurrent requests for
        different clinics cannot leak into each other."""
        import copy

        other = copy.copy(self)
        other.clinic_id = clinic_id
        return other

    # -- session handling ---------------------------------------------
    @contextmanager
    def _tx(self, clinic_id: int | None = None) -> Iterator[Session]:
        """One transaction with the tenancy GUC set transaction-local
        (``SET LOCAL`` via ``set_config(..., true)``): the setting
        dies with the transaction, so a pooled connection can never
        leak one clinic's identity into the next checkout."""
        session = self._sessions()
        try:
            with session.begin():
                cid = clinic_id if clinic_id is not None else self.clinic_id
                session.execute(
                    text("SELECT set_config('app.current_clinic_id', "
                         ":cid, true)"),
                    {"cid": str(cid)},
                )
                yield session
        finally:
            session.close()

    # -- timezone conversion (DB boundary) -----------------------------
    def _to_utc_dt(self, dt: datetime) -> datetime:
        return to_utc(dt, self.tz)

    def _from_stored(self, value: datetime) -> datetime:
        return ensure_aware(value, self.tz)

    def _row_to_appointment(self, row: AppointmentRow) -> Appointment:
        return Appointment(
            id=row.id,
            patient_name=row.patient_name,
            phone=row.phone,
            doctor=row.doctor,
            reason=row.reason,
            start=self._from_stored(row.start),
            end=self._from_stored(row.end),
            status=row.status,
            created_at=self._from_stored(row.created_at),
            reminder_sent=bool(row.reminder_sent),
        )

    # -- clinics --------------------------------------------------------
    def create_clinic(self, config: ClinicConfig) -> Clinic:
        """Provision a tenant from a ClinicConfig. Operator action —
        run as the DB owner (the ``clinics`` table has no INSERT
        policy for the restricted app role on purpose)."""
        with self._tx() as session:
            clinic = Clinic(
                name=config.name, phone=config.phone,
                address=config.address, hours=config.hours,
                consultation_fee=config.consultation_fee,
                doctors=[d.model_dump() for d in config.doctors],
                services=list(config.services),
                slot_minutes=config.slot_minutes,
                work_start=config.work_start, work_end=config.work_end,
                working_days=list(config.working_days),
                timezone=config.timezone)
            session.add(clinic)
            session.flush()
            logger.info("clinic_created id=%s name=%s", clinic.id, clinic.name)
            return clinic

    def get_clinic(self, clinic_id: int) -> Clinic | None:
        with self._tx(clinic_id) as session:
            return session.get(Clinic, clinic_id)

    def get_clinic_config(self, clinic_id: int) -> ClinicConfig | None:
        """The tenant's stored config (DV-9), or None when the
        clinic does not exist. Callers fall back to the config.yaml
        clinic when this returns None."""
        with self._tx(clinic_id) as session:
            row = session.get(Clinic, clinic_id)
            return clinic_row_to_config(row) if row is not None else None

    def get_clinic_settings(self, clinic_id: int) -> dict | None:
        """Settings payload for one clinic (see
        :func:`clinic_row_to_settings`); None when it does not exist."""
        with self._tx(clinic_id) as session:
            row = session.get(Clinic, clinic_id)
            return clinic_row_to_settings(row) if row is not None else None

    def update_clinic_config(self, clinic_id: int,
                             patch: dict) -> dict | None:
        """Apply a partial settings patch (already stripped to the
        fields the caller sent) to one clinic's stored config.
        The merged config is re-validated as a whole
        (:class:`ClinicConfig` — bad timezone, end-before-start,
        empty doctor list are all rejected), so a PATCH can never
        leave a clinic unbookable. Returns the new settings payload,
        or None when the clinic does not exist. Raises
        :class:`ValueError` / pydantic ``ValidationError`` on a bad
        patch — the caller translates that into a 422."""
        patch = dict(patch)
        plivo_number = patch.pop("plivo_number", None)
        # Defence in depth: subscription fields are webhook-only.
        # ClinicSettingsIn does not accept them, but a future caller
        # passing them here must never flip a clinic's paid status.
        for key in ("subscription_active", "subscription_status",
                    "subscription_id", "current_period_end",
                    "grace_until", "past_due_since"):
            patch.pop(key, None)
        with self._tx(clinic_id) as session:
            row = session.get(Clinic, clinic_id)
            if row is None:
                return None
            current = clinic_row_to_config(row)
            merged = current.model_dump()
            merged.update(patch)
            new_config = ClinicConfig.model_validate(merged)
            if not new_config.doctors:
                raise ValueError(
                    "clinic needs at least one doctor to take bookings.")
            row.name = new_config.name
            row.phone = new_config.phone
            row.address = new_config.address
            row.hours = new_config.hours
            row.consultation_fee = new_config.consultation_fee
            row.doctors = [d.model_dump() for d in new_config.doctors]
            row.services = list(new_config.services)
            row.slot_minutes = new_config.slot_minutes
            row.work_start = new_config.work_start
            row.work_end = new_config.work_end
            row.working_days = list(new_config.working_days)
            row.timezone = new_config.timezone
            if plivo_number is not None:
                row.plivo_number = plivo_number
            session.flush()
            return clinic_row_to_settings(row)

    def get_clinic_by_plivo_number(self, number: str) -> int | None:
        """Tenant id for a dialled Plivo number (Step 2). Numbers are
        compared by their last 10 digits, so ``+919876543210``,
        ``919876543210`` and ``9876543210`` all match the same clinic.
        Returns None when no clinic has that number (the caller falls
        back to the default clinic with a warning)."""
        import re as _re

        digits = _re.sub(r"\D", "", number or "")
        if not digits:
            return None
        with self._tx() as session:
            rows = session.execute(
                select(Clinic.id, Clinic.plivo_number)).all()
        for clinic_id, stored in rows:
            stored_digits = _re.sub(r"\D", "", stored or "")
            if not stored_digits:
                continue
            if len(digits) >= 10 and len(stored_digits) >= 10:
                if digits[-10:] == stored_digits[-10:]:
                    return clinic_id
            elif digits == stored_digits:
                return clinic_id
        return None

    # -- billing (Step 4: Razorpay) --------------------------------------
    def get_subscription_state(self, clinic_id: int) -> dict:
        """One clinic's stored subscription state (the gating
        decision reads this). Empty/unknown clinic -> the honest
        'not_configured' state, never a faked 'active'."""
        with self._tx(clinic_id) as session:
            row = session.get(Clinic, clinic_id)
            if row is None:
                return {"status": "not_configured", "active": False,
                        "subscription_id": None,
                        "razorpay_customer_id": None,
                        "current_period_end": None,
                        "past_due_since": None, "grace_until": None}
            return {
                "status": row.subscription_status or "not_configured",
                "active": bool(row.subscription_active),
                "subscription_id": row.subscription_id,
                "razorpay_customer_id": row.razorpay_customer_id,
                "current_period_end": row.current_period_end,
                "past_due_since": row.past_due_since,
                "grace_until": row.grace_until,
            }

    def update_subscription(self, clinic_id: int, **fields) -> dict | None:
        """Apply a webhook-driven subscription change (only the
        billing module calls this — never an API handler). Only the
        known subscription fields are written; anything else in
        ``fields`` is ignored, so a stray key can never write an
        arbitrary column. Returns the new state, or None when the
        clinic does not exist."""
        allowed = {
            "status": "subscription_status", "active": "subscription_active",
            "subscription_id": "subscription_id",
            "razorpay_customer_id": "razorpay_customer_id",
            "current_period_end": "current_period_end",
            "past_due_since": "past_due_since",
            "grace_until": "grace_until",
        }
        with self._tx(clinic_id) as session:
            row = session.get(Clinic, clinic_id)
            if row is None:
                return None
            for key, value in fields.items():
                column = allowed.get(key)
                if column is not None:
                    setattr(row, column, value)
            session.flush()
            # Build the return from this row (not a second session:
            # the outer transaction has not committed yet, so a
            # fresh read on another connection would see stale data).
            return {
                "status": row.subscription_status or "not_configured",
                "active": bool(row.subscription_active),
                "subscription_id": row.subscription_id,
                "razorpay_customer_id": row.razorpay_customer_id,
                "current_period_end": row.current_period_end,
                "past_due_since": row.past_due_since,
                "grace_until": row.grace_until,
            }

    def get_clinic_by_subscription_id(self, subscription_id: str) -> int | None:
        """Tenant id for a Razorpay subscription id (webhook
        resolution). None when no clinic has that subscription —
        the webhook is then recorded and ignored, never applied to
        the wrong clinic."""
        if not subscription_id:
            return None
        with self._tx() as session:
            row = session.execute(
                select(Clinic.id).where(
                    Clinic.subscription_id == subscription_id)
            ).scalar_one_or_none()
            return row

    def record_billing_event(self, clinic_id: int | None, event_id: str,
                             event_type: str, subscription_id: str | None,
                             payload: dict) -> int | None:
        """Store one webhook event verbatim. Returns the row id, or
        None when the event id is already stored (idempotency — the
        caller treats that as a duplicate delivery)."""
        with self._tx(clinic_id if clinic_id is not None else 0) as session:
            existing = session.execute(
                select(BillingEventRow.id).where(
                    BillingEventRow.event_id == event_id)
            ).scalar_one_or_none()
            if existing is not None:
                return None
            row = BillingEventRow(
                clinic_id=clinic_id, event_id=event_id,
                event_type=event_type, subscription_id=subscription_id,
                payload=json.loads(json.dumps(payload)))
            session.add(row)
            session.flush()
            return row.id

    def get_billing_event(self, event_id: str) -> dict | None:
        with self._tx() as session:
            row = session.execute(
                select(BillingEventRow).where(
                    BillingEventRow.event_id == event_id)
            ).scalar_one_or_none()
            if row is None:
                return None
            return {"id": row.id, "clinic_id": row.clinic_id,
                    "event_id": row.event_id,
                    "event_type": row.event_type,
                    "subscription_id": row.subscription_id,
                    "status": "", "created_at": row.created_at.isoformat()}

    def list_billing_events(self, clinic_id: int | None = None,
                            limit: int = 50) -> list[dict]:
        """Billing history for one clinic (the dashboard's payment /
        invoice history): newest first. The stored payload is not
        returned whole — only the event type, subscription and time,
        so no Razorpay internals leak to the dashboard."""
        cid = clinic_id if clinic_id is not None else self.clinic_id
        with self._tx(cid) as session:
            rows = session.execute(
                select(BillingEventRow)
                .where(BillingEventRow.clinic_id == cid)
                .order_by(BillingEventRow.id.desc()).limit(limit)
            ).scalars().all()
            return [{
                "id": r.id, "clinic_id": r.clinic_id,
                "event_id": r.event_id, "event_type": r.event_type,
                "subscription_id": r.subscription_id,
                "created_at": r.created_at.isoformat(),
            } for r in rows]

    # -- WhatsApp opt-ins (Step 4) ----------------------------------------
    def get_whatsapp_opt_in(self, phone: str) -> bool:
        """True only when this clinic has a row for the phone saying
        opted_in=True. No row (or a False row) means not opted in —
        silence is not consent."""
        with self._tx() as session:
            row = session.execute(
                select(WhatsAppOptInRow).where(
                    WhatsAppOptInRow.clinic_id == self.clinic_id,
                    WhatsAppOptInRow.phone == phone)
            ).scalar_one_or_none()
            return bool(row and row.opted_in)

    def set_whatsapp_opt_in(self, phone: str, opted_in: bool) -> None:
        """Record an opt-in / opt-out for one phone number (upsert).
        Booking with ``whatsapp_opt_in=true`` and a STOP reply both
        land here."""
        from datetime import UTC, datetime

        with self._tx() as session:
            row = session.execute(
                select(WhatsAppOptInRow).where(
                    WhatsAppOptInRow.clinic_id == self.clinic_id,
                    WhatsAppOptInRow.phone == phone)
            ).scalar_one_or_none()
            if row is None:
                session.add(WhatsAppOptInRow(
                    clinic_id=self.clinic_id, phone=phone,
                    opted_in=opted_in))
            else:
                row.opted_in = opted_in
                row.updated_at = datetime.now(UTC)

    # -- DLT compliance (Step 5) -----------------------------------------
    def is_phone_blocked(self, phone: str) -> bool:
        """True when the number is on this clinic's DND/blocklist."""
        with self._tx() as session:
            row = session.execute(
                select(DndBlocklistRow).where(
                    DndBlocklistRow.clinic_id == self.clinic_id,
                    DndBlocklistRow.phone == phone)
            ).scalar_one_or_none()
            return row is not None

    def block_phone(self, phone: str, reason: str = "") -> None:
        """Add a number to the blocklist (idempotent — a second
        block of the same number only updates the reason)."""
        with self._tx() as session:
            row = session.execute(
                select(DndBlocklistRow).where(
                    DndBlocklistRow.clinic_id == self.clinic_id,
                    DndBlocklistRow.phone == phone)
            ).scalar_one_or_none()
            if row is None:
                session.add(DndBlocklistRow(
                    clinic_id=self.clinic_id, phone=phone, reason=reason))
            else:
                row.reason = reason

    def list_blocked_phones(self) -> list[dict]:
        """The clinic's blocklist (masked phones are the caller's
        job — this is an operator view; the API never exposes it)."""
        with self._tx() as session:
            rows = session.execute(
                select(DndBlocklistRow).where(
                    DndBlocklistRow.clinic_id == self.clinic_id)
                .order_by(DndBlocklistRow.id)).scalars().all()
            return [{"phone": r.phone, "reason": r.reason,
                     "created_at": r.created_at.isoformat()}
                    for r in rows]

    def get_template_status(self, name: str) -> str | None:
        """``approved`` / ``pending`` / ``rejected`` for one template
        name, or None when the clinic never registered it (which the
        dispatcher treats as not approved)."""
        with self._tx() as session:
            row = session.execute(
                select(MessageTemplateRow).where(
                    MessageTemplateRow.clinic_id == self.clinic_id,
                    MessageTemplateRow.name == name)
            ).scalar_one_or_none()
            return row.status if row is not None else None

    def register_template(self, name: str, category: str = "utility",
                          status: str = "pending") -> None:
        """Register (or update) one template's approval status.
        Upsert: re-registering an approved template as pending
        (e.g. after a Meta rejection) revokes sending immediately."""
        from datetime import UTC, datetime

        if status not in ("pending", "approved", "rejected"):
            raise ValueError(
                f"template status must be pending/approved/rejected, "
                f"got {status!r}.")
        with self._tx() as session:
            row = session.execute(
                select(MessageTemplateRow).where(
                    MessageTemplateRow.clinic_id == self.clinic_id,
                    MessageTemplateRow.name == name)
            ).scalar_one_or_none()
            if row is None:
                session.add(MessageTemplateRow(
                    clinic_id=self.clinic_id, name=name,
                    category=category, status=status))
            else:
                row.category = category
                row.status = status
                row.updated_at = datetime.now(UTC)

    def list_templates(self) -> list[dict]:
        """The clinic's template registry (name, category, status)."""
        with self._tx() as session:
            rows = session.execute(
                select(MessageTemplateRow).where(
                    MessageTemplateRow.clinic_id == self.clinic_id)
                .order_by(MessageTemplateRow.name)).scalars().all()
            return [{"name": r.name, "category": r.category,
                     "status": r.status,
                     "updated_at": r.updated_at.isoformat()}
                    for r in rows]

    def seed_default_clinic(self, settings: Settings) -> Clinic:
        """Idempotent: return the clinic named in config.yaml if it
        exists, else create it. This is the clinic the SQLite data
        migrates into."""
        with self._tx() as session:
            existing = session.execute(
                select(Clinic).where(Clinic.name == settings.clinic.name)
            ).scalar_one_or_none()
            if existing is not None:
                self.clinic_id = existing.id
                return existing
        clinic = self.create_clinic(settings.clinic)
        self.clinic_id = clinic.id
        return clinic

    # -- audit ----------------------------------------------------------
    def log_audit(self, actor: str, action: str, entity_type: str = "",
                  entity_id: str = "", details: dict | None = None,
                  clinic_id: int | None = None) -> None:
        """Append one audit row. ``clinic_id=None`` means a
        system-level event (e.g. a failed login, where no clinic is
        known yet); the row is stored with a NULL clinic and the
        RLS policy allows exactly that. Booking methods write their
        audit rows inline in the same transaction instead."""
        row = AuditLogRow(
            clinic_id=clinic_id, actor=actor, action=action,
            entity_type=entity_type, entity_id=str(entity_id),
            details=details or {})
        with self._tx(clinic_id if clinic_id is not None else 0) as session:
            session.add(row)

    # -- idempotency keys (architecture v2 §5) -------------------------
    def get_idempotency(self, clinic_id: int, key: str) -> dict | None:
        with self._tx(clinic_id) as session:
            row = session.execute(
                select(IdempotencyKeyRow).where(
                    IdempotencyKeyRow.clinic_id == clinic_id,
                    IdempotencyKeyRow.key == key)
            ).scalar_one_or_none()
            if row is None:
                return None
            return {"request_hash": row.request_hash,
                    "status_code": row.status_code,
                    "response": dict(row.response or {})}

    def save_idempotency(self, clinic_id: int, key: str,
                         request_hash: str, status_code: int,
                         response: dict) -> None:
        with self._tx(clinic_id) as session:
            exists = session.execute(
                select(IdempotencyKeyRow.id).where(
                    IdempotencyKeyRow.clinic_id == clinic_id,
                    IdempotencyKeyRow.key == key)
            ).scalar_one_or_none()
            if exists is None:
                session.add(IdempotencyKeyRow(
                    clinic_id=clinic_id, key=key,
                    request_hash=request_hash, status_code=status_code,
                    response=response))

    def list_audit(self, clinic_id: int | None = None,
                   limit: int = 100) -> list[dict]:
        cid = clinic_id if clinic_id is not None else self.clinic_id
        with self._tx(cid) as session:
            rows = session.execute(
                select(AuditLogRow)
                .where(AuditLogRow.clinic_id == cid)
                .order_by(AuditLogRow.id.desc()).limit(limit)
            ).scalars().all()
            return [{
                "id": r.id, "clinic_id": r.clinic_id, "actor": r.actor,
                "action": r.action, "entity_type": r.entity_type,
                "entity_id": r.entity_id, "details": r.details,
                "created_at": r.created_at.isoformat(),
            } for r in rows]

    # -- appointments ---------------------------------------------------
    def create_appointment(
        self, patient_name: str, phone: str, doctor: str, reason: str,
        start: datetime, end: datetime, actor: str = "system",
    ) -> Appointment:
        if ensure_aware(start, self.tz) >= ensure_aware(end, self.tz):
            raise ValueError("Appointment start must be before its end.")
        start_utc = self._to_utc_dt(start)
        end_utc = self._to_utc_dt(end)
        with self._tx() as session:
            # Serialise writers for this doctor: the overlap check
            # and the insert are one atomic step, and no second
            # transaction for the same doctor can slip between them.
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": _advisory_key(self.clinic_id, doctor)})
            if self._overlaps_in(session, doctor, start_utc, end_utc):
                raise ConflictError(
                    f"{doctor} already has an appointment overlapping "
                    f"{ensure_aware(start, self.tz).strftime('%Y-%m-%d %H:%M')}.")
            row = AppointmentRow(
                clinic_id=self.clinic_id, patient_name=patient_name,
                phone=phone, doctor=doctor, reason=reason,
                start=start_utc, end=end_utc, status="booked")
            session.add(row)
            session.flush()
            session.add(AuditLogRow(
                clinic_id=self.clinic_id, actor=actor,
                action="booking_created", entity_type="appointment",
                entity_id=str(row.id),
                details={"doctor": doctor,
                         "start": start_utc.isoformat()}))
            appt = self._row_to_appointment(row)
        logger.info("booking_created id=%s doctor=%s start=%s phone=%s",
                    appt.id, doctor, start_utc.isoformat(),
                    mask_phone(phone))
        return appt

    def get_appointment(self, appointment_id: int) -> Appointment | None:
        with self._tx() as session:
            row = session.execute(
                select(AppointmentRow).where(
                    AppointmentRow.id == appointment_id,
                    AppointmentRow.clinic_id == self.clinic_id)
            ).scalar_one_or_none()
            return self._row_to_appointment(row) if row else None

    def list_appointments(
        self, status: str | None = None, doctor: str | None = None
    ) -> list[Appointment]:
        with self._tx() as session:
            query = select(AppointmentRow).where(
                AppointmentRow.clinic_id == self.clinic_id)
            if status:
                query = query.where(AppointmentRow.status == status)
            if doctor:
                query = query.where(AppointmentRow.doctor == doctor)
            rows = session.execute(
                query.order_by(AppointmentRow.start)).scalars().all()
            return [self._row_to_appointment(r) for r in rows]

    def find_by_phone(self, phone: str) -> list[Appointment]:
        with self._tx() as session:
            rows = session.execute(
                select(AppointmentRow).where(
                    AppointmentRow.clinic_id == self.clinic_id,
                    AppointmentRow.phone == phone,
                    AppointmentRow.status == "booked")
                .order_by(AppointmentRow.start)).scalars().all()
            return [self._row_to_appointment(r) for r in rows]

    def cancel_appointment(
        self, appointment_id: int, actor: str = "system",
    ) -> Appointment | None:
        with self._tx() as session:
            row = session.execute(
                select(AppointmentRow).where(
                    AppointmentRow.id == appointment_id,
                    AppointmentRow.clinic_id == self.clinic_id)
            ).scalar_one_or_none()
            if row is None or row.status == "cancelled":
                return None
            row.status = "cancelled"
            session.add(AuditLogRow(
                clinic_id=self.clinic_id, actor=actor,
                action="booking_cancelled", entity_type="appointment",
                entity_id=str(row.id),
                details={"doctor": row.doctor,
                         "start": row.start.isoformat()}))
            session.flush()
            appt = self._row_to_appointment(row)
        logger.info("booking_cancelled id=%s doctor=%s start=%s",
                    appointment_id, appt.doctor,
                    self._to_utc_dt(appt.start).isoformat())
        return appt

    def reschedule_appointment(
        self, appointment_id: int, new_start: datetime, new_end: datetime,
        actor: str = "system",
    ) -> Appointment:
        with self._tx() as session:
            row = session.execute(
                select(AppointmentRow).where(
                    AppointmentRow.id == appointment_id,
                    AppointmentRow.clinic_id == self.clinic_id)
            ).scalar_one_or_none()
            if row is None:
                raise ValueError(f"No appointment with id {appointment_id}.")
            if row.status == "cancelled":
                raise ValueError("Cannot reschedule a cancelled appointment.")
            new_start_utc = self._to_utc_dt(new_start)
            new_end_utc = self._to_utc_dt(new_end)
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": _advisory_key(self.clinic_id, row.doctor)})
            if self._overlaps_in(session, row.doctor, new_start_utc,
                                 new_end_utc, exclude_id=appointment_id):
                raise ConflictError(
                    f"{row.doctor} already has an appointment overlapping "
                    f"{ensure_aware(new_start, self.tz).strftime('%Y-%m-%d %H:%M')}.")
            row.start = new_start_utc
            row.end = new_end_utc
            row.reminder_sent = False
            session.add(AuditLogRow(
                clinic_id=self.clinic_id, actor=actor,
                action="booking_rescheduled", entity_type="appointment",
                entity_id=str(row.id),
                details={"doctor": row.doctor,
                         "new_start": new_start_utc.isoformat()}))
            session.flush()
            appt = self._row_to_appointment(row)
        logger.info("booking_rescheduled id=%s doctor=%s new_start=%s",
                    appointment_id, appt.doctor, new_start_utc.isoformat())
        return appt

    def mark_reminder_sent(self, appointment_id: int) -> None:
        with self._tx() as session:
            row = session.execute(
                select(AppointmentRow).where(
                    AppointmentRow.id == appointment_id,
                    AppointmentRow.clinic_id == self.clinic_id)
            ).scalar_one_or_none()
            if row is not None:
                row.reminder_sent = True

    def _overlaps(
        self, doctor: str, start: datetime, end: datetime,
        exclude_id: int | None = None,
    ) -> bool:
        """True if a booked appointment for this doctor overlaps
        [start, end). Used by slots/conversation; same signature as
        the SQLite store."""
        with self._tx() as session:
            return self._overlaps_in(
                session, doctor, self._to_utc_dt(start),
                self._to_utc_dt(end), exclude_id)

    def _overlaps_utc(
        self, doctor: str, start_utc: str, end_utc: str,
        exclude_id: int | None = None,
    ) -> bool:
        with self._tx() as session:
            return self._overlaps_in(
                session, doctor, datetime.fromisoformat(start_utc),
                datetime.fromisoformat(end_utc), exclude_id)

    def _overlaps_in(self, session: Session, doctor: str,
                     start_utc: datetime, end_utc: datetime,
                     exclude_id: int | None = None) -> bool:
        query = select(AppointmentRow.id).where(
            AppointmentRow.clinic_id == self.clinic_id,
            AppointmentRow.doctor == doctor,
            AppointmentRow.status == "booked",
            AppointmentRow.start < end_utc,
            AppointmentRow.end > start_utc)
        if exclude_id is not None:
            query = query.where(AppointmentRow.id != exclude_id)
        return session.execute(query).first() is not None

    # -- call logs --------------------------------------------------------
    def log_call(
        self, caller_phone: str, transcript: list[dict], outcome: str,
        created_at: datetime | None = None,
    ) -> int:
        """Log one call. ``created_at`` is normally now; the
        migration passes the original SQLite timestamp so a re-run
        can recognise rows it already moved."""
        with self._tx() as session:
            row = CallLogRow(
                clinic_id=self.clinic_id, caller_phone=caller_phone,
                transcript=json.loads(json.dumps(transcript)),
                outcome=outcome)
            if created_at is not None:
                row.created_at = self._to_utc_dt(created_at)
            session.add(row)
            session.flush()
            return row.id

    def list_call_logs(self) -> list[dict]:
        with self._tx() as session:
            rows = session.execute(
                select(CallLogRow).where(
                    CallLogRow.clinic_id == self.clinic_id)
                .order_by(CallLogRow.id.desc())).scalars().all()
            return [{
                "id": r.id,
                "caller_phone": r.caller_phone,
                "transcript": r.transcript,
                "outcome": r.outcome,
                "created_at": r.created_at.isoformat(),
            } for r in rows]

    def purge_call_logs(self, cutoff: datetime,
                        dry_run: bool = True) -> int:
        """Retention purge (see receptionist/retention.py): count —
        or, when ``dry_run`` is False, delete — this clinic's call
        logs created strictly before ``cutoff``. Scoped to
        ``clinic_id`` like every other query (RLS is the second
        line). Returns the matched count; on execute that is also
        the deleted count. The audit event is written by the
        caller (retention.purge_expired_call_logs)."""
        cutoff_utc = self._to_utc_dt(cutoff)
        with self._tx() as session:
            matched = session.execute(
                select(func.count()).select_from(CallLogRow).where(
                    CallLogRow.clinic_id == self.clinic_id,
                    CallLogRow.created_at < cutoff_utc)
            ).scalar_one()
            if matched and not dry_run:
                session.execute(
                    delete(CallLogRow).where(
                        CallLogRow.clinic_id == self.clinic_id,
                        CallLogRow.created_at < cutoff_utc))
                logger.info(
                    "call_logs_purged clinic_id=%s deleted=%s cutoff=%s",
                    self.clinic_id, matched, cutoff_utc.isoformat())
            return int(matched)


def postgres_url_from_env() -> str | None:
    """DATABASE_URL when set (empty string counts as unset)."""
    import os

    url = os.getenv("DATABASE_URL", "").strip()
    return url or None


def default_test_url() -> str:
    """Postgres used by the test suite when TEST_DATABASE_URL is
    unset: the local pgserver instance on port 54399 (see
    scripts/local_postgres.sh)."""
    import os

    return os.getenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres@127.0.0.1:54399/postgres")
