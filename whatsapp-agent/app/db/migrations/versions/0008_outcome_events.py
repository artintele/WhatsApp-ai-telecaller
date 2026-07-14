"""outcome_events

Append-only billable-outcome ledger (Wedge A).

Revision ID: 0008
Revises: 0007
Create Date: 2026-06-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB
UUID = postgresql.UUID


def upgrade() -> None:
    op.create_table(
        "outcome_events",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=True),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency", sa.String(8), nullable=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("detail", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_outcome_events"),
        sa.CheckConstraint(
            "type IN ('booked_demo', 'qualified_lead', 'recovered_payment', 'conversion')",
            name="ck_outcome_events_type_valid",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_outcome_events_idempotency_key"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"],
                                name="fk_outcome_events_contact_id_contacts", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"],
                                name="fk_outcome_events_conversation_id_conversations", ondelete="SET NULL"),
    )
    op.create_index("ix_outcome_events_org_id", "outcome_events", ["org_id"])
    op.create_index("ix_outcome_events_type", "outcome_events", ["type"])


def downgrade() -> None:
    op.drop_table("outcome_events")
