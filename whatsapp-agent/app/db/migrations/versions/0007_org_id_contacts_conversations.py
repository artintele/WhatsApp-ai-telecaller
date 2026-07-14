"""org_id on contacts + conversations (first-class tenant boundary)

Adds org_id, backfills it (contacts from attributes.org_id, conversations from their
contact), then indexes it. ``server_default`` keeps existing rows valid during the add;
the app sets org_id explicitly on new rows (Meta page->org map / WABA->org).

Revision ID: 0007
Revises: 0006
Create Date: 2026-06-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contacts", sa.Column("org_id", sa.String(64), nullable=False, server_default="org-demo"))
    op.add_column("conversations", sa.Column("org_id", sa.String(64), nullable=False, server_default="org-demo"))

    # Backfill: contacts from their stored attributes, conversations from their contact.
    op.execute(
        "UPDATE contacts SET org_id = attributes->>'org_id' "
        "WHERE attributes ? 'org_id' AND COALESCE(attributes->>'org_id', '') <> ''"
    )
    op.execute(
        "UPDATE conversations c SET org_id = ct.org_id "
        "FROM contacts ct WHERE c.contact_id = ct.id"
    )

    op.create_index("ix_contacts_org_id", "contacts", ["org_id"])
    op.create_index("ix_conversations_org_id", "conversations", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_conversations_org_id", table_name="conversations")
    op.drop_index("ix_contacts_org_id", table_name="contacts")
    op.drop_column("conversations", "org_id")
    op.drop_column("contacts", "org_id")
