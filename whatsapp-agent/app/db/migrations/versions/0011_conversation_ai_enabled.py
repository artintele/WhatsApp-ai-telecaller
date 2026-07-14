"""conversations.ai_enabled

Per-conversation AI autopilot flag. When false (human takeover), the inbound loop
stays silent and a human replies. Hand-back flips it back to true.

Revision ID: 0011
Revises: 0010
Create Date: 2026-06-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("conversations", "ai_enabled")
