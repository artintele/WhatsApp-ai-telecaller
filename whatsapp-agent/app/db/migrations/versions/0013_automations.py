"""automations

Smart Triggers (When→Then) — org-scoped automation rules.

Revision ID: 0013
Revises: 0012
Create Date: 2026-06-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB
UUID = postgresql.UUID


def upgrade() -> None:
    op.create_table(
        "automations",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("when_event", sa.String(32), nullable=False),
        sa.Column("then_action", sa.String(32), nullable=False),
        sa.Column("params", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_automations"),
        sa.CheckConstraint(
            "when_event IN ('new_lead', 'meta_lead', 'stage_changed', 'sequence_ended')",
            name="ck_automations_when_event_valid",
        ),
        sa.CheckConstraint(
            "then_action IN ('start_sequence', 'move_stage', 'stop_sequence')",
            name="ck_automations_then_action_valid",
        ),
    )
    op.create_index("ix_automations_org_id", "automations", ["org_id"])


def downgrade() -> None:
    op.drop_table("automations")
