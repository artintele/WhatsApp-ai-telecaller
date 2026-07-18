"""sequence audience category

Adds ``sequences.category`` — the default patient-lifecycle audience a sequence
targets — so the console can enroll a whole category into a drip in one click.

See app/services/audience.py for the category vocabulary.

Revision ID: 0019
Revises: 0018
Create Date: 2026-07-17
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sequences", sa.Column("category", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("sequences", "category")
