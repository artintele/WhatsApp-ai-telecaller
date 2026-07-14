"""kb_chunk org_id (tenant isolation)

Adds the org_id tenant-isolation column + index to kb_chunk. Retrieval is always
scoped by org_id so one org cannot read another's knowledge.

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "kb_chunk",
        sa.Column("org_id", sa.String(64), nullable=False, server_default="default"),
    )
    op.create_index("ix_kb_chunk_org_id", "kb_chunk", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_kb_chunk_org_id", table_name="kb_chunk")
    op.drop_column("kb_chunk", "org_id")
