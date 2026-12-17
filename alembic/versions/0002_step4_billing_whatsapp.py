"""Step 4 schema: Razorpay billing + WhatsApp opt-ins.

Adds to ``clinics``: subscription_status, subscription_id,
razorpay_customer_id, current_period_end, past_due_since,
grace_until. New tables: billing_events (Razorpay webhook events,
event_id unique — the idempotency key) and whatsapp_optins
(per-clinic, per-phone opt-in; no row = not opted in). Applies the
RLS policies for the new tables from receptionist.models
(the same statements PostgresStore.ensure_schema() applies).

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa

from receptionist.models import POSTGRES_DDL_STEP4

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.add_column(
        "clinics",
        sa.Column("subscription_status", sa.String(20),
                  nullable=False, server_default="not_configured"))
    alembic_op.add_column(
        "clinics",
        sa.Column("subscription_id", sa.String(100), nullable=True))
    alembic_op.add_column(
        "clinics",
        sa.Column("razorpay_customer_id", sa.String(100), nullable=True))
    alembic_op.add_column(
        "clinics",
        sa.Column("current_period_end", sa.DateTime(timezone=True),
                  nullable=True))
    alembic_op.add_column(
        "clinics",
        sa.Column("past_due_since", sa.DateTime(timezone=True),
                  nullable=True))
    alembic_op.add_column(
        "clinics",
        sa.Column("grace_until", sa.DateTime(timezone=True),
                  nullable=True))
    alembic_op.create_table(
        "billing_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=True),
        sa.Column("event_id", sa.String(100), nullable=False,
                  unique=True),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("subscription_id", sa.String(100), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False, default=dict),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="SET NULL"),
    )
    alembic_op.create_table(
        "whatsapp_optins",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("opted_in", sa.Boolean(), nullable=False, default=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("clinic_id", "phone",
                            name="uq_whatsapp_optins_clinic_phone"),
    )
    alembic_op.create_index("ix_billing_events_clinic", "billing_events",
                            ["clinic_id"])
    alembic_op.create_index("ix_billing_events_subscription",
                            "billing_events", ["subscription_id"])
    # Step 4 RLS only (the base DDL ran in 0001, before these tables
    # existed — see receptionist.models.POSTGRES_DDL_STEP4).
    alembic_op.execute(POSTGRES_DDL_STEP4)


def downgrade() -> None:
    from alembic import op as alembic_op

    # Dropping the tables also drops their RLS policies.
    alembic_op.drop_table("whatsapp_optins")
    alembic_op.drop_table("billing_events")
    for column in ("grace_until", "past_due_since", "current_period_end",
                   "razorpay_customer_id", "subscription_id",
                   "subscription_status"):
        alembic_op.drop_column("clinics", column)
