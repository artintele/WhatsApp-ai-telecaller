"""products + sales_inquiries

Adds the org-scoped product catalog and the sales_inquiry table for logged
buy-intent.

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-23
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB
UUID = postgresql.UUID


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("sku", sa.String(64), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(64), nullable=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("features", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("attributes", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_products"),
    )
    op.create_index("ix_products_org_id", "products", ["org_id"])

    op.create_table(
        "sales_inquiries",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("product_id", UUID(as_uuid=True), nullable=True),
        sa.Column("intent_score", sa.Float(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        sa.Column("language", sa.String(8), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_sales_inquiries"),
        sa.CheckConstraint("status IN ('new', 'qualified', 'won', 'lost')", name="ck_sales_inquiries_status_valid"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"],
                                name="fk_sales_inquiries_contact_id_contacts", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"],
                                name="fk_sales_inquiries_conversation_id_conversations", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"],
                                name="fk_sales_inquiries_product_id_products", ondelete="SET NULL"),
    )
    op.create_index("ix_sales_inquiries_org_id", "sales_inquiries", ["org_id"])
    op.create_index("ix_sales_inquiries_contact_id", "sales_inquiries", ["contact_id"])


def downgrade() -> None:
    op.drop_table("sales_inquiries")
    op.drop_table("products")
