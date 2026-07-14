"""protection_events

Audit table for inbound-protection actions.

Revision ID: 0005
Revises: 0004
Create Date: 2026-06-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UUID = postgresql.UUID


def upgrade() -> None:
    op.create_table(
        "protection_events",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("identifier", sa.String(128), nullable=True),
        sa.Column("path", sa.String(255), nullable=True),
        sa.Column("score", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_protection_events"),
    )
    op.create_index("ix_protection_events_kind", "protection_events", ["kind"])
    op.create_index("ix_protection_events_occurred_at", "protection_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_table("protection_events")
