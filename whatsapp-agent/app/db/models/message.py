"""messages — every inbound and outbound message.

Inbound rows are written by the webhook; outbound rows by the sender. ``status``
tracks the outbound delivery lifecycle (queued -> sent -> delivered -> read / failed)
and is updated from BSP status callbacks correlated via ``wa_message_id`` (wamid).

Phase: 1.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

DIRECTIONS = ("inbound", "outbound")
STATUSES = ("received", "queued", "sent", "delivered", "read", "failed")
# The medium a message travelled on. Voice events (call summaries) share the
# conversation timeline with WhatsApp messages so a follow-up can reference them.
CHANNELS = ("whatsapp", "voice")


class Message(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Set on outbound template sends (NULL for free-form / inbound).
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("templates.id", ondelete="SET NULL"),
        nullable=True,
    )

    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    # Transport channel: 'whatsapp' (default) or 'voice' (a call summary on the timeline).
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="whatsapp",
                                         server_default="whatsapp")
    # WhatsApp wamid; unique when present, used to match status callbacks.
    wa_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    # 'text', 'template', 'interactive', 'image', 'audio', 'document', ...
    message_type: Mapped[str] = mapped_column(String(32), nullable=False, default="text")

    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Full structured payload (template params, media refs, interactive replies).
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    # Outbound lifecycle; NULL for inbound (use direction to distinguish).
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Who produced an outbound message: 'agent_ai', 'human', 'system'.
    sent_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("direction IN ('inbound', 'outbound')", name="direction_valid"),
        CheckConstraint("channel IN ('whatsapp', 'voice')", name="channel_valid"),
        CheckConstraint(
            "status IS NULL OR status IN "
            "('received', 'queued', 'sent', 'delivered', 'read', 'failed')",
            name="status_valid",
        ),
        Index("ix_messages_conversation_id", "conversation_id"),
        Index("ix_messages_contact_id", "contact_id"),
    )
