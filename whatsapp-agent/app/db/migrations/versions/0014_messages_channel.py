"""messages.channel

Tag each message with its transport channel (whatsapp | voice) so call summaries
and chat messages share one conversation timeline (Phase 7, Stage 1).

Revision ID: 0014
Revises: 0013
Create Date: 2026-06-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("channel", sa.String(16), nullable=False, server_default="whatsapp"),
    )
    op.create_check_constraint(
        "ck_messages_channel_valid", "messages", "channel IN ('whatsapp', 'voice')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_messages_channel_valid", "messages", type_="check")
    op.drop_column("messages", "channel")
