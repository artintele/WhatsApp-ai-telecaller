"""contact audience category

Adds a first-class ``contacts.category`` column (patient-lifecycle grouping) so
sequences and broadcasts can target an audience by category instead of a
hand-built JSON filter. Backfills from ``attributes->>'category'`` for any rows
that stored it in the attributes bag before the column existed.

See app/services/audience.py for the category vocabulary.

Revision ID: 0018
Revises: 0017
Create Date: 2026-07-17
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contacts", sa.Column("category", sa.String(32), nullable=True))
    op.create_index("ix_contacts_category", "contacts", ["category"])
    # Backfill from the attributes JSONB bag where a category was stashed earlier.
    op.execute(
        "UPDATE contacts SET category = attributes->>'category' "
        "WHERE category IS NULL AND attributes ? 'category'"
    )


def downgrade() -> None:
    op.drop_index("ix_contacts_category", table_name="contacts")
    op.drop_column("contacts", "category")
