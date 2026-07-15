"""production console fields

The DB-backed operator repository (production mode) needs a handful of fields
the in-memory MOCK repo carried implicitly:

- conversations.stage        — the CRM pipeline stage (new_lead → … → closed)
- org_id on sequences, templates, broadcasts, numbers, sequence_enrollments —
  the tenant key every console read/write filters by
- templates.attributes       — quality stats (rating, block/report rates, counts)
- broadcasts.stats           — blocked / reported / converted counters
- sequence_enrollments.anchor_at + schedule — appointment-anchored reminder
  times (T-24h / T-2h fire relative to the appointment, not enrollment)

Revision ID: 0017
Revises: 0016
Create Date: 2026-07-16
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations",
                  sa.Column("stage", sa.String(32), nullable=False, server_default="new_lead"))
    for table in ("sequences", "templates", "broadcasts", "numbers", "sequence_enrollments"):
        op.add_column(table, sa.Column("org_id", sa.String(64), nullable=True))
        op.create_index(f"ix_{table}_org_id", table, ["org_id"])
    op.add_column("templates",
                  sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()),
                            nullable=False, server_default="{}"))
    op.add_column("broadcasts",
                  sa.Column("stats", postgresql.JSONB(astext_type=sa.Text()),
                            nullable=False, server_default="{}"))
    op.add_column("sequence_enrollments", sa.Column("anchor_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sequence_enrollments",
                  sa.Column("schedule", postgresql.JSONB(astext_type=sa.Text()),
                            nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("sequence_enrollments", "schedule")
    op.drop_column("sequence_enrollments", "anchor_at")
    op.drop_column("broadcasts", "stats")
    op.drop_column("templates", "attributes")
    for table in ("sequences", "templates", "broadcasts", "numbers", "sequence_enrollments"):
        op.drop_index(f"ix_{table}_org_id", table_name=table)
        op.drop_column(table, "org_id")
    op.drop_column("conversations", "stage")
