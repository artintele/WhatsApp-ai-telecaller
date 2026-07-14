"""business_profiles

Per-org onboarding profile (details/hours/locations/policies).

Revision ID: 0010
Revises: 0009
Create Date: 2026-06-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB
UUID = postgresql.UUID


def upgrade() -> None:
    op.create_table(
        "business_profiles",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("policies", sa.Text(), nullable=True),
        sa.Column("hours", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("locations", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("attributes", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_business_profiles"),
        sa.UniqueConstraint("org_id", name="uq_business_profiles_org_id"),
    )
    op.create_index("ix_business_profiles_org_id", "business_profiles", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_business_profiles_org_id", table_name="business_profiles")
    op.drop_table("business_profiles")
