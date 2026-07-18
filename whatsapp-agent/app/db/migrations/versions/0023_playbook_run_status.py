"""playbook_run status

Adds ``playbook_runs.status`` (active/completed) so the send dispatcher can tell
which runs still have pending timeline items to deliver.

Revision ID: 0023
Revises: 0022
Create Date: 2026-07-18
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("playbook_runs",
                  sa.Column("status", sa.String(16), nullable=False, server_default="active"))


def downgrade() -> None:
    op.drop_column("playbook_runs", "status")
