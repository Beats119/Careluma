"""Step 5 schema: DLT compliance tables.

New tables: dnd_blocklist (per-clinic, per-phone DND/blocklist;
never messaged on any channel) and message_templates (per-clinic
approved-template registry; only ``approved`` templates may be
sent). Applies the RLS policies for the new tables from
receptionist.models (the same statements
PostgresStore.ensure_schema() applies).

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa

from receptionist.models import POSTGRES_DDL_STEP5

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.create_table(
        "dnd_blocklist",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False, default=""),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("clinic_id", "phone",
                            name="uq_dnd_blocklist_clinic_phone"),
    )
    alembic_op.create_table(
        "message_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clinic_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("category", sa.String(20), nullable=False,
                  default="utility"),
        sa.Column("status", sa.String(20), nullable=False,
                  default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("clinic_id", "name",
                            name="uq_message_templates_clinic_name"),
    )
    alembic_op.create_index("ix_dnd_blocklist_clinic", "dnd_blocklist",
                            ["clinic_id"])
    alembic_op.create_index("ix_message_templates_clinic",
                            "message_templates", ["clinic_id"])
    alembic_op.execute(POSTGRES_DDL_STEP5)


def downgrade() -> None:
    from alembic import op as alembic_op

    alembic_op.drop_index("ix_message_templates_clinic",
                          table_name="message_templates")
    alembic_op.drop_index("ix_dnd_blocklist_clinic",
                          table_name="dnd_blocklist")
    alembic_op.drop_table("message_templates")
    alembic_op.drop_table("dnd_blocklist")
