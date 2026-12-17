"""Step 1 schema: multi-clinic Postgres tables + RLS.

Creates: clinics, users, appointments_pg, call_logs_pg, audit_log,
then the Row-Level Security policies and the SECURITY DEFINER login
lookup from receptionist.models.POSTGRES_DDL (the same statements
PostgresStore.ensure_schema() applies, so migration and code can
never drift apart).

Revision ID: 0001
Revises: (none — first migration)
"""

from __future__ import annotations

import sqlalchemy as sa

from receptionist.models import POSTGRES_DDL

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.create_table(
        "clinics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("phone", sa.String(30), nullable=False, default=""),
        sa.Column("address", sa.Text(), nullable=False, default=""),
        sa.Column("hours", sa.Text(), nullable=False, default=""),
        sa.Column("consultation_fee", sa.String(100), default=""),
        sa.Column("doctors", sa.JSON(),
                  nullable=False, default=list),
        sa.Column("services", sa.JSON(),
                  nullable=False, default=list),
        sa.Column("slot_minutes", sa.Integer(), nullable=False, default=30),
        sa.Column("work_start", sa.String(5), nullable=False, default="09:00"),
        sa.Column("work_end", sa.String(5), nullable=False, default="19:00"),
        sa.Column("working_days", sa.JSON(),
                  nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False,
                  default="Asia/Kolkata"),
        sa.Column("plivo_number", sa.String(30), nullable=True),
        sa.Column("plivo_auth_id_ref", sa.String(200), nullable=True),
        sa.Column("plivo_auth_token_ref", sa.String(200), nullable=True),
        sa.Column("subscription_active", sa.Boolean(), default=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    alembic_op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(200), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, default=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
    )
    alembic_op.create_table(
        "appointments_pg",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("patient_name", sa.String(200), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("doctor", sa.String(200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, default=""),
        sa.Column("start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, default="booked"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reminder_sent", sa.Boolean(), nullable=False, default=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
    )
    alembic_op.create_table(
        "call_logs_pg",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("caller_phone", sa.String(20), nullable=False, default=""),
        sa.Column("transcript", sa.JSON(),
                  nullable=False, default=list),
        sa.Column("outcome", sa.String(100), nullable=False, default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
    )
    alembic_op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=True),
        sa.Column("actor", sa.String(254), nullable=False, default="system"),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False, default=""),
        sa.Column("entity_id", sa.String(50), nullable=False, default=""),
        sa.Column("details", sa.JSON(),
                  nullable=False, default=dict),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="SET NULL"),
    )
    alembic_op.create_index("ix_appointments_pg_clinic_start",
                            "appointments_pg", ["clinic_id", "start"])
    alembic_op.create_index("ix_appointments_pg_clinic_doctor",
                            "appointments_pg", ["clinic_id", "doctor"])
    alembic_op.create_index("ix_call_logs_pg_clinic", "call_logs_pg",
                            ["clinic_id"])
    alembic_op.create_index("ix_audit_log_clinic", "audit_log", ["clinic_id"])
    alembic_op.create_index("ix_users_clinic", "users", ["clinic_id"])
    alembic_op.execute(POSTGRES_DDL)


def downgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.execute(
        "DROP FUNCTION IF EXISTS auth_get_user_by_email(text)")
    for table in ("audit_log", "call_logs_pg", "appointments_pg",
                  "users", "clinics"):
        alembic_op.drop_table(table)
