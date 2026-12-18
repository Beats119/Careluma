"""Platform layer: idempotency keys + query-pattern indexes.

New table: idempotency_keys (per-clinic Idempotency-Key store for
mutating API calls; architecture v2 §5). New indexes follow the
dashboard query patterns: appointments by (clinic, status, start),
call logs and audit by (clinic, created_at). Applies the RLS policy
for the new table from receptionist.models (the same statements
PostgresStore.ensure_schema() applies).

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa

from receptionist.models import POSTGRES_DDL_STEP6

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False, default=dict),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("clinic_id", "key",
                            name="uq_idempotency_clinic_key"),
    )
    alembic_op.create_index(
        "ix_appointments_pg_clinic_status_start", "appointments_pg",
        ["clinic_id", "status", "start"])
    alembic_op.create_index(
        "ix_call_logs_pg_clinic_created", "call_logs_pg",
        ["clinic_id", "created_at"])
    alembic_op.create_index(
        "ix_audit_log_clinic_created", "audit_log",
        ["clinic_id", "created_at"])
    alembic_op.execute(POSTGRES_DDL_STEP6)


def downgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.drop_index("ix_audit_log_clinic_created",
                          table_name="audit_log")
    alembic_op.drop_index("ix_call_logs_pg_clinic_created",
                          table_name="call_logs_pg")
    alembic_op.drop_index("ix_appointments_pg_clinic_status_start",
                          table_name="appointments_pg")
    alembic_op.drop_table("idempotency_keys")
