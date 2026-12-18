"""SQLAlchemy 2 ORM models for the Postgres-backed store (Step 1).

Every tenant table carries ``clinic_id``. Tenancy is enforced twice:
app-level scoping in :mod:`receptionist.pgstore` (the primary defence)
and Postgres Row-Level Security policies in :data:`POSTGRES_DDL`
(defence in depth — effective when the API connects as the restricted
``receptionist_app`` role, see ``docs/decisions.md`` DV-4).

Timezone rule (unchanged from the SQLite store): datetimes are stored
as UTC ``TIMESTAMP WITH TIME ZONE`` and converted to clinic-local
time at the DB boundary.

Per-tenant telephony fields (``plivo_number``, ``plivo_auth_id_ref``,
``plivo_auth_token_ref``) hold *references only* — e.g. the name of
the environment variable or vault key that holds the credential for
that clinic. Secrets themselves are never stored in the database.
The Plivo reseller rule means each clinic brings its own approved
application/number; no shared number is ever hardcoded.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Role(str, enum.Enum):
    """Clinic roles. ``owner`` manages users + billing for one clinic;
    ``doctor`` and ``receptionist`` work the bookings of that clinic."""

    OWNER = "owner"
    DOCTOR = "doctor"
    RECEPTIONIST = "receptionist"


class Base(DeclarativeBase):
    pass


class Clinic(Base):
    """One tenant. Config that used to live only in ``config.yaml``
    (name, hours, doctors, fees, timezone) now lives here too, so a
    second clinic can be provisioned without a second install."""

    __tablename__ = "clinics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    hours: Mapped[str] = mapped_column(Text, nullable=False, default="")
    consultation_fee: Mapped[str] = mapped_column(String(100), default="")
    doctors: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    services: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    slot_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    work_start: Mapped[str] = mapped_column(String(5), nullable=False, default="09:00")
    work_end: Mapped[str] = mapped_column(String(5), nullable=False, default="19:00")
    working_days: Mapped[list] = mapped_column(
        JSON, nullable=False, default=lambda: [0, 1, 2, 3, 4, 5])
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Asia/Kolkata")
    # Per-tenant telephony: references only, never secrets.
    plivo_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    plivo_auth_id_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    plivo_auth_token_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    subscription_active: Mapped[bool] = mapped_column(Boolean, default=False)
    # Step 4 (Razorpay): the stored subscription state. Mutated ONLY
    # by verified webhooks (receptionist/billing.py) — never by a
    # client-supplied settings PATCH. ``subscription_status`` is the
    # source of truth; ``subscription_active`` mirrors "active" for
    # the dashboard's quick check.
    subscription_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="not_configured")
    subscription_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True)
    razorpay_customer_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    # Dunning: a failed payment sets past_due_since + grace_until
    # (now + GRACE_DAYS); service stays on until grace_until.
    past_due_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    grace_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))

    users: Mapped[list[User]] = relationship("User", back_populates="clinic")
    appointments: Mapped[list[AppointmentRow]] = relationship(
        "AppointmentRow", back_populates="clinic")
    call_logs: Mapped[list[CallLogRow]] = relationship(
        "CallLogRow", back_populates="clinic")


class User(Base):
    """Login account, scoped to one clinic. Passwords are bcrypt
    hashes (see :mod:`receptionist.auth`); no plaintext ever stored.
    Email is unique across all clinics — one login per person."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    hashed_password: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))

    clinic: Mapped[Clinic] = relationship("Clinic", back_populates="users")

    @property
    def role_enum(self) -> Role:
        return Role(self.role)


class AppointmentRow(Base):
    """One booking. ``start``/``end`` are UTC timestamptz in the DB;
    the store converts them to clinic-local datetimes on read."""

    __tablename__ = "appointments_pg"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    patient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    doctor: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="booked")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))
    reminder_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    clinic: Mapped[Clinic] = relationship("Clinic", back_populates="appointments")


class CallLogRow(Base):
    """One patient call: transcript + outcome. The caller phone is
    stored (needed to look bookings up); it is masked in *logs*."""

    __tablename__ = "call_logs_pg"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    caller_phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    transcript: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    outcome: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))

    clinic: Mapped[Clinic] = relationship("Clinic", back_populates="call_logs")


class BillingEventRow(Base):
    """One Razorpay webhook event, stored verbatim. The ``event_id``
    is Razorpay's idempotency key (unique): a replayed delivery is
    acknowledged but never applied twice. This table is also the
    billing dashboard's payment/invoice history — no separate
    invoice store exists in Step 4."""

    __tablename__ = "billing_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinics.id", ondelete="SET NULL"), nullable=True)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False,
                                          unique=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    subscription_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))


class WhatsAppOptInRow(Base):
    """One patient's WhatsApp reminder opt-in, per clinic. A row
    only exists when the patient (or an operator) set the flag
    explicitly; *no row means not opted in* — silence is not
    consent, and the dispatcher never messages a number without a
    row saying opted_in=True. STOP replies flip the flag off."""

    __tablename__ = "whatsapp_optins"
    __table_args__ = (
        UniqueConstraint("clinic_id", "phone",
                         name="uq_whatsapp_optins_clinic_phone"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    opted_in: Mapped[bool] = mapped_column(Boolean, nullable=False,
                                           default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))


class DndBlocklistRow(Base):
    """One number on a clinic's DND/blocklist (Step 5, TRAI TCCCPR
    2018). A listed number is never messaged on any channel — the
    dispatcher checks this table before WhatsApp *and* SMS. Rows are
    never auto-purged (see compliance.RETENTION_DAYS): a block must
    outlive every retention window."""

    __tablename__ = "dnd_blocklist"
    __table_args__ = (
        UniqueConstraint("clinic_id", "phone",
                         name="uq_dnd_blocklist_clinic_phone"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False,
                                        default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))


class MessageTemplateRow(Base):
    """One outbound message template and its approval status
    (Step 5). Only ``approved`` templates may be sent — the
    dispatcher refuses WhatsApp sends for any other status, and a
    template with no row at all is not approved. ``category`` is
    ``utility`` (appointment reminders) or ``marketing``; this
    product only ever sends utility. The registry records *this
    install's* view of approval: Meta approval (WhatsApp) and DLT
    approval (SMS) are the external facts, entered here by the
    operator once the provider confirms them."""

    __tablename__ = "message_templates"
    __table_args__ = (
        UniqueConstraint("clinic_id", "name",
                         name="uq_message_templates_clinic_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False,
                                          default="utility")
    status: Mapped[str] = mapped_column(String(20), nullable=False,
                                        default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))


class AuditLogRow(Base):
    """Append-only audit trail. Written by the store on every booking
    create/cancel/reschedule and by auth on login events. No update
    or delete path exists in code, and the RLS policy below grants no
    UPDATE/DELETE, so the DB enforces append-only too. Patient PII is
    deliberately minimal: ids, doctor, times — never a full phone
    number or a transcript."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int | None] = mapped_column(
        ForeignKey("clinics.id", ondelete="SET NULL"), nullable=True)
    actor: Mapped[str] = mapped_column(String(254), nullable=False, default="system")
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    entity_id: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))


class IdempotencyKeyRow(Base):
    """One Idempotency-Key for a mutating API call (architecture v2
    §5). Unique per clinic: a retried booking POST replays the stored
    response instead of double-booking; reuse with a different
    payload hash is rejected by the API layer. Rows are pruned by
    retention policy (24h+); the response body carries no secrets."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("clinic_id", "key",
                         name="uq_idempotency_clinic_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    clinic_id: Mapped[int] = mapped_column(
        ForeignKey("clinics.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response: Mapped[dict] = mapped_column(JSON, nullable=False,
                                           default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(UTC))


Index("ix_appointments_pg_clinic_start", AppointmentRow.clinic_id,
      AppointmentRow.start)
Index("ix_appointments_pg_clinic_doctor", AppointmentRow.clinic_id,
      AppointmentRow.doctor)
Index("ix_call_logs_pg_clinic", CallLogRow.clinic_id)
Index("ix_audit_log_clinic", AuditLogRow.clinic_id)
Index("ix_users_clinic", User.clinic_id)
Index("ix_billing_events_clinic", BillingEventRow.clinic_id)
Index("ix_billing_events_subscription", BillingEventRow.subscription_id)
Index("ix_dnd_blocklist_clinic", DndBlocklistRow.clinic_id)
Index("ix_message_templates_clinic", MessageTemplateRow.clinic_id)
# Query-pattern indexes (architecture v2 §3): dashboard lists filter
# by clinic+status ordered by start; call/audit lists are
# clinic-scoped newest-first.
Index("ix_appointments_pg_clinic_status_start",
      AppointmentRow.clinic_id, AppointmentRow.status,
      AppointmentRow.start)
Index("ix_call_logs_pg_clinic_created", CallLogRow.clinic_id,
      CallLogRow.created_at)
Index("ix_audit_log_clinic_created", AuditLogRow.clinic_id,
      AuditLogRow.created_at)

# ---------------------------------------------------------------------------
# Postgres-only DDL: Row-Level Security + the login lookup function.
# Shared by Alembic (canonical migration) and PostgresStore.ensure_schema()
# so the two can never drift apart. Applied only when the dialect is
# PostgreSQL; the SQLite fallback path never sees it.
#
# Tenancy token: the session sets ``app.current_clinic_id`` (SET LOCAL,
# transaction-scoped) before touching tenant data. The restricted app
# role can then only see rows of its own clinic; with the GUC unset it
# sees nothing. The table owner / superuser bypasses RLS by design —
# that is why provisioning (clinic/user creation) runs as the owner
# and the API runs as the restricted role in production.
#
# ``clinics`` and ``users`` have no INSERT policy on purpose: creating
# a clinic or a user is an operator action (CLI / migration, as the
# owner), never a tenant API action, and there is no self-registration
# endpoint in Step 1.
#
# Login needs to find a user *before* its clinic is known, so the
# lookup goes through the SECURITY DEFINER function below, which
# bypasses RLS and returns exactly one row by email. Everything else
# reads ``users`` through the scoped policy.
# ---------------------------------------------------------------------------
POSTGRES_DDL = """
ALTER TABLE clinics ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE appointments_pg ENABLE ROW LEVEL SECURITY;
ALTER TABLE call_logs_pg ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS clinic_self ON clinics;
CREATE POLICY clinic_self ON clinics
  USING (id::text = current_setting('app.current_clinic_id', true));

DROP POLICY IF EXISTS users_scoped ON users;
CREATE POLICY users_scoped ON users
  USING (clinic_id::text = current_setting('app.current_clinic_id', true));

DROP POLICY IF EXISTS appointments_scoped ON appointments_pg;
CREATE POLICY appointments_scoped ON appointments_pg
  USING (clinic_id::text = current_setting('app.current_clinic_id', true))
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true));

DROP POLICY IF EXISTS call_logs_scoped ON call_logs_pg;
CREATE POLICY call_logs_scoped ON call_logs_pg
  USING (clinic_id::text = current_setting('app.current_clinic_id', true))
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true));

DROP POLICY IF EXISTS audit_select_scoped ON audit_log;
CREATE POLICY audit_select_scoped ON audit_log
  USING (clinic_id::text = current_setting('app.current_clinic_id', true)
         OR clinic_id IS NULL);
DROP POLICY IF EXISTS audit_insert_scoped ON audit_log;
CREATE POLICY audit_insert_scoped ON audit_log FOR INSERT
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true)
              OR clinic_id IS NULL);

CREATE OR REPLACE FUNCTION auth_get_user_by_email(p_email text)
RETURNS SETOF users
LANGUAGE sql STABLE SECURITY DEFINER AS
$$ SELECT * FROM users WHERE lower(email) = lower(p_email) $$;
"""

# Step 4 RLS for the new tables (billing_events, whatsapp_optins).
# Kept separate from POSTGRES_DDL on purpose: migration 0001 runs
# the base DDL before these tables exist, and 0002 runs this block
# after creating them. ``apply_postgres_ddl`` runs both, so code
# and migration can never drift apart.
POSTGRES_DDL_STEP4 = """
ALTER TABLE billing_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE whatsapp_optins ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS billing_events_scoped ON billing_events;
CREATE POLICY billing_events_scoped ON billing_events
  USING (clinic_id::text = current_setting('app.current_clinic_id', true)
         OR clinic_id IS NULL)
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true)
              OR clinic_id IS NULL);

DROP POLICY IF EXISTS whatsapp_optins_scoped ON whatsapp_optins;
CREATE POLICY whatsapp_optins_scoped ON whatsapp_optins
  USING (clinic_id::text = current_setting('app.current_clinic_id', true))
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true));
"""


# Step 5 RLS for the compliance tables (dnd_blocklist,
# message_templates). Kept separate like POSTGRES_DDL_STEP4: migration
# 0003 runs this block after creating the tables; apply_postgres_ddl
# runs all three, so code and migration can never drift apart.
POSTGRES_DDL_STEP5 = """
ALTER TABLE dnd_blocklist ENABLE ROW LEVEL SECURITY;
ALTER TABLE message_templates ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS dnd_blocklist_scoped ON dnd_blocklist;
CREATE POLICY dnd_blocklist_scoped ON dnd_blocklist
  USING (clinic_id::text = current_setting('app.current_clinic_id', true))
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true));

DROP POLICY IF EXISTS message_templates_scoped ON message_templates;
CREATE POLICY message_templates_scoped ON message_templates
  USING (clinic_id::text = current_setting('app.current_clinic_id', true))
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true));
"""


POSTGRES_DDL_STEP6 = """
ALTER TABLE idempotency_keys ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS idempotency_scoped ON idempotency_keys;
CREATE POLICY idempotency_scoped ON idempotency_keys
  USING (clinic_id::text = current_setting('app.current_clinic_id', true))
  WITH CHECK (clinic_id::text = current_setting('app.current_clinic_id', true));
"""


def apply_postgres_ddl(connection) -> None:
    """Run :data:`POSTGRES_DDL`, :data:`POSTGRES_DDL_STEP4` and
    :data:`POSTGRES_DDL_STEP5` on a raw DBAPI connection. psycopg
    accepts each multi-statement script in one execute(). Called
    after ``create_all``, so every table exists by the time the RLS
    statements run."""
    connection.exec_driver_sql(POSTGRES_DDL)
    connection.exec_driver_sql(POSTGRES_DDL_STEP4)
    connection.exec_driver_sql(POSTGRES_DDL_STEP5)
    connection.exec_driver_sql(POSTGRES_DDL_STEP6)


def _valid_role(role: str) -> str:
    if not role.replace("_", "").isalnum() or role[0].isdigit():
        raise ValueError(f"invalid role name {role!r}.")
    return role


def create_app_role(connection, role: str = "receptionist_app",
                    password: str | None = None) -> None:
    """Create the restricted role the API connects as in production
    and grant it only the privileges it needs. The role owns nothing,
    so RLS applies to it in full. No-op if the role already exists.
    A password must be supplied by the caller (env/CLI), never a
    default — this helper refuses to create a passwordless role."""
    if not password:
        raise ValueError(
            "create_app_role needs an explicit password (from the "
            "environment or the operator); refusing a passwordless role.")
    role = _valid_role(role)
    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
        {"role": role},
    ).fetchone()
    if exists is None:
        # CREATE ROLE takes no bind parameters, so the statement is
        # built in Python: the role name passed _valid_role (letters,
        # digits, underscore only) and the password is escaped as a
        # SQL string literal ('' for '). No user input reaches the
        # server unescaped.
        safe_password = password.replace("'", "''")
        connection.exec_driver_sql(
            f"CREATE ROLE {role} LOGIN PASSWORD '{safe_password}'")
    for table in ("clinics", "users", "appointments_pg", "call_logs_pg",
                  "audit_log", "billing_events", "whatsapp_optins",
                  "dnd_blocklist", "message_templates", "idempotency_keys"):
        connection.exec_driver_sql(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {role}")
    for seq in ("clinics_id_seq", "users_id_seq", "appointments_pg_id_seq",
                "call_logs_pg_id_seq", "audit_log_id_seq",
                "billing_events_id_seq", "whatsapp_optins_id_seq",
                "dnd_blocklist_id_seq", "message_templates_id_seq",
                "idempotency_keys_id_seq"):
        connection.exec_driver_sql(
            f"GRANT USAGE, SELECT ON SEQUENCE {seq} TO {role}")
    connection.exec_driver_sql(
        "GRANT EXECUTE ON FUNCTION auth_get_user_by_email(text) "
        f"TO {role}")
