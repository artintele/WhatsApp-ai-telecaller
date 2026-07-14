"""team_members: operator accounts + RBAC + timezone + capacity

Grow team_members into the operator-account store: a console login
(username + PBKDF2 password_hash), an RBAC role (owner/admin/agent), the rep's
timezone (working hours are evaluated in it), and an open-lead capacity cap.

Revision ID: 0012
Revises: 0011
Create Date: 2026-06-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("team_members", sa.Column("role", sa.String(length=16), nullable=False,
                                            server_default="agent"))
    op.add_column("team_members", sa.Column("username", sa.String(length=128), nullable=True))
    op.add_column("team_members", sa.Column("password_hash", sa.String(length=255), nullable=True))
    op.add_column("team_members", sa.Column("timezone", sa.String(length=64), nullable=True))
    op.add_column("team_members", sa.Column("max_open_leads", sa.Integer(), nullable=False,
                                            server_default="0"))
    op.create_unique_constraint("uq_team_members_username", "team_members", ["username"])


def downgrade() -> None:
    op.drop_constraint("uq_team_members_username", "team_members", type_="unique")
    op.drop_column("team_members", "max_open_leads")
    op.drop_column("team_members", "timezone")
    op.drop_column("team_members", "password_hash")
    op.drop_column("team_members", "username")
    op.drop_column("team_members", "role")
