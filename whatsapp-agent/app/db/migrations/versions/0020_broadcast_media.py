"""broadcast media attachment

Adds ``broadcasts.media`` (JSONB) so a campaign can carry a poster/image, a PDF or
other document, a video, or a link+CTA alongside its approved template.

Revision ID: 0020
Revises: 0019
Create Date: 2026-07-17
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("broadcasts",
                  sa.Column("media", postgresql.JSONB(astext_type=sa.Text()),
                            nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("broadcasts", "media")
