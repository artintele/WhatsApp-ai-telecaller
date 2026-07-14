"""team_members + lead_assignments

Adds the sales team roster and the append-only lead-assignment audit table.

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB
UUID = postgresql.UUID


def upgrade() -> None:
    op.create_table(
        "team_members",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("vertical", sa.String(32), nullable=True),
        sa.Column("skills", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("working_hours", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("weight", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("attributes", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_team_members"),
    )
    op.create_index("ix_team_members_org_id", "team_members", ["org_id"])

    op.create_table(
        "lead_assignments",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("lead_key", sa.String(128), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=True),
        sa.Column("team_member_id", UUID(as_uuid=True), nullable=True),
        sa.Column("strategy", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="assigned"),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_lead_assignments"),
        sa.CheckConstraint("status IN ('assigned', 'reassigned', 'queued', 'closed')",
                           name="ck_lead_assignments_status_valid"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"],
                                name="fk_lead_assignments_contact_id_contacts", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["team_member_id"], ["team_members.id"],
                                name="fk_lead_assignments_team_member_id_team_members", ondelete="SET NULL"),
    )
    op.create_index("ix_lead_assignments_org_id", "lead_assignments", ["org_id"])
    op.create_index("ix_lead_assignments_lead_key", "lead_assignments", ["lead_key"])


def downgrade() -> None:
    op.drop_table("lead_assignments")
    op.drop_table("team_members")
