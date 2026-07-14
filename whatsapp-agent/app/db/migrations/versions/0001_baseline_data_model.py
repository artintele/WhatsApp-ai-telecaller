"""baseline data model

Phase 1 baseline: contacts, consent_events (append-only), conversations,
messages, templates, numbers, quality_events, sequences, sequence_enrollments,
broadcasts, kb_chunk. Enables the pgvector extension and installs the
append-only trigger on consent_events.

Revision ID: 0001
Revises:
Create Date: 2026-06-23
"""
from __future__ import annotations

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB
UUID = postgresql.UUID

# Append-only enforcement for consent_events: any UPDATE/DELETE raises.
_CONSENT_GUARD_FN = """
CREATE OR REPLACE FUNCTION consent_events_prevent_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'consent_events is append-only: % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql
""".strip()

_CONSENT_GUARD_TRIGGER = """
CREATE TRIGGER consent_events_no_mutation
BEFORE UPDATE OR DELETE ON consent_events
FOR EACH ROW EXECUTE FUNCTION consent_events_prevent_mutation()
""".strip()


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "contacts",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("wa_id", sa.String(32), nullable=False),
        sa.Column("phone_e164", sa.String(32), nullable=True),
        sa.Column("profile_name", sa.String(255), nullable=True),
        sa.Column("full_name", sa.String(255), nullable=True),
        sa.Column("preferred_language", sa.String(8), nullable=True),
        sa.Column("vertical", sa.String(32), nullable=False),
        sa.Column("crm_external_id", sa.String(128), nullable=True),
        sa.Column("is_opted_in", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("opted_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_unsubscribed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("attributes", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_contacts"),
        sa.UniqueConstraint("wa_id", name="uq_contacts_wa_id"),
    )
    op.create_index("ix_contacts_vertical", "contacts", ["vertical"])

    op.create_table(
        "numbers",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("phone_number_id", sa.String(64), nullable=False),
        sa.Column("waba_id", sa.String(64), nullable=True),
        sa.Column("display_phone", sa.String(32), nullable=False),
        sa.Column("label", sa.String(128), nullable=True),
        sa.Column("vertical", sa.String(32), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'warming'")),
        sa.Column("quality_rating", sa.String(16), nullable=False, server_default=sa.text("'UNKNOWN'")),
        sa.Column("messaging_limit_tier", sa.String(32), nullable=True),
        sa.Column("daily_send_cap", sa.Integer(), nullable=True),
        sa.Column("warmup_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_numbers"),
        sa.UniqueConstraint("phone_number_id", name="uq_numbers_phone_number_id"),
        sa.CheckConstraint(
            "status IN ('active', 'warming', 'paused', 'restricted', 'disabled')",
            name="ck_numbers_status_valid",
        ),
        sa.CheckConstraint(
            "quality_rating IN ('GREEN', 'YELLOW', 'RED', 'UNKNOWN')",
            name="ck_numbers_quality_rating_valid",
        ),
    )

    op.create_table(
        "templates",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("vertical", sa.String(32), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("components", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("provider_template_id", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_templates"),
        sa.UniqueConstraint("name", "language", name="uq_templates_name_language"),
        sa.CheckConstraint(
            "category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION')",
            name="ck_templates_category_valid",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'PAUSED', 'DISABLED')",
            name="ck_templates_status_valid",
        ),
    )

    op.create_table(
        "sequences",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("vertical", sa.String(32), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("steps", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_sequences"),
        sa.UniqueConstraint("key", name="uq_sequences_key"),
    )

    op.create_table(
        "conversations",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=False),
        sa.Column("number_id", UUID(as_uuid=True), nullable=True),
        sa.Column("vertical", sa.String(32), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default=sa.text("'open'")),
        sa.Column("window_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_outbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_to", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
        sa.CheckConstraint("state IN ('open', 'closed', 'handoff')", name="ck_conversations_state_valid"),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"], name="fk_conversations_contact_id_contacts", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["number_id"], ["numbers.id"], name="fk_conversations_number_id_numbers", ondelete="SET NULL"
        ),
    )
    op.create_index("ix_conversations_contact_id", "conversations", ["contact_id"])
    op.create_index("ix_conversations_window_expires_at", "conversations", ["window_expires_at"])

    op.create_table(
        "consent_events",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("legal_basis", sa.String(64), nullable=True),
        sa.Column("source_text", sa.Text(), nullable=True),
        sa.Column("context", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_consent_events"),
        sa.CheckConstraint(
            "event_type IN ('opt_in', 'opt_out', 'stop', 'resubscribe', 'dnd_scrub')",
            name="ck_consent_events_event_type_valid",
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"], name="fk_consent_events_contact_id_contacts", ondelete="RESTRICT"
        ),
    )
    op.create_index("ix_consent_events_contact_id", "consent_events", ["contact_id"])

    op.create_table(
        "messages",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=False),
        sa.Column("template_id", UUID(as_uuid=True), nullable=True),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("wa_message_id", sa.String(128), nullable=True),
        sa.Column("message_type", sa.String(32), nullable=False, server_default=sa.text("'text'")),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("payload", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(16), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("sent_by", sa.String(32), nullable=True),
        sa.Column("status_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_messages"),
        sa.UniqueConstraint("wa_message_id", name="uq_messages_wa_message_id"),
        sa.CheckConstraint("direction IN ('inbound', 'outbound')", name="ck_messages_direction_valid"),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('received', 'queued', 'sent', 'delivered', 'read', 'failed')",
            name="ck_messages_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"],
            name="fk_messages_conversation_id_conversations", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"], name="fk_messages_contact_id_contacts", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["template_id"], ["templates.id"], name="fk_messages_template_id_templates", ondelete="SET NULL"
        ),
    )
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])
    op.create_index("ix_messages_contact_id", "messages", ["contact_id"])

    op.create_table(
        "quality_events",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("number_id", UUID(as_uuid=True), nullable=True),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=True),
        sa.Column("message_id", UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("old_value", sa.String(32), nullable=True),
        sa.Column("new_value", sa.String(32), nullable=True),
        sa.Column("detail", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_quality_events"),
        sa.CheckConstraint(
            "event_type IN ('delivered', 'read', 'blocked', 'reported', 'failed', "
            "'quality_update', 'tier_change')",
            name="ck_quality_events_event_type_valid",
        ),
        sa.ForeignKeyConstraint(
            ["number_id"], ["numbers.id"], name="fk_quality_events_number_id_numbers", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"], name="fk_quality_events_contact_id_contacts", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["message_id"], ["messages.id"], name="fk_quality_events_message_id_messages", ondelete="SET NULL"
        ),
    )
    op.create_index("ix_quality_events_number_id", "quality_events", ["number_id"])
    op.create_index("ix_quality_events_event_type", "quality_events", ["event_type"])

    op.create_table(
        "sequence_enrollments",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("sequence_id", UUID(as_uuid=True), nullable=False),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("current_step", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_sequence_enrollments"),
        sa.UniqueConstraint(
            "sequence_id", "contact_id", name="uq_sequence_enrollments_sequence_contact"
        ),
        sa.CheckConstraint(
            "state IN ('active', 'completed', 'paused', 'cancelled')",
            name="ck_sequence_enrollments_state_valid",
        ),
        sa.ForeignKeyConstraint(
            ["sequence_id"], ["sequences.id"],
            name="fk_sequence_enrollments_sequence_id_sequences", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"],
            name="fk_sequence_enrollments_contact_id_contacts", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_sequence_enrollments_next_run_at", "sequence_enrollments", ["next_run_at"])

    op.create_table(
        "broadcasts",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("vertical", sa.String(32), nullable=True),
        sa.Column("template_id", UUID(as_uuid=True), nullable=False),
        sa.Column("number_id", UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("segment", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("send_rate_per_minute", sa.Integer(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_recipients", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sent_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("delivered_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_broadcasts"),
        sa.CheckConstraint(
            "status IN ('draft', 'scheduled', 'running', 'paused', 'completed', 'cancelled')",
            name="ck_broadcasts_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["template_id"], ["templates.id"], name="fk_broadcasts_template_id_templates", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["number_id"], ["numbers.id"], name="fk_broadcasts_number_id_numbers", ondelete="SET NULL"
        ),
    )

    op.create_table(
        "kb_chunk",
        sa.Column("id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("vertical", sa.String(32), nullable=False),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("source_uri", sa.String(1024), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("title", sa.String(512), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("language", sa.String(8), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=1024), nullable=False),
        sa.Column("attributes", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="pk_kb_chunk"),
    )
    op.create_index("ix_kb_chunk_vertical", "kb_chunk", ["vertical"])
    op.create_index(
        "ix_kb_chunk_embedding_hnsw",
        "kb_chunk",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    # consent_events is append-only: block UPDATE/DELETE at the database.
    op.execute(_CONSENT_GUARD_FN)
    op.execute(_CONSENT_GUARD_TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS consent_events_no_mutation ON consent_events")
    op.execute("DROP FUNCTION IF EXISTS consent_events_prevent_mutation()")

    op.drop_table("kb_chunk")
    op.drop_table("broadcasts")
    op.drop_table("sequence_enrollments")
    op.drop_table("quality_events")
    op.drop_table("messages")
    op.drop_table("consent_events")
    op.drop_table("conversations")
    op.drop_table("sequences")
    op.drop_table("templates")
    op.drop_table("numbers")
    op.drop_table("contacts")
    # The 'vector' extension is left installed (other objects may rely on it).
