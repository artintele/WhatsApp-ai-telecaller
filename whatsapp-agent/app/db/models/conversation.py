"""conversations — one open dialogue thread per contact, with the 24h window.

``window_expires_at`` is the heart of the customer-service-window rule: free-form
replies are only allowed while ``now() < window_expires_at``. It is refreshed to
inbound + 24h on every inbound message; outside it, only approved templates may be
sent. Window enforcement itself lives in the anti-ban gate (not wired here yet).

Phase: 1.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

STATES = ("open", "closed", "handoff")


class Conversation(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "conversations"

    # Tenant isolation boundary (first-class; backfilled from the contact's org).
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="org-demo")
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Sending number this thread is bound to (pool rotation lands in Phase 2/3).
    number_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("numbers.id", ondelete="SET NULL"),
        nullable=True,
    )

    vertical: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")

    # 24h customer-service window. NULL until the first inbound opens a window.
    window_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Set when handed to a human (state='handoff'); free text agent identifier.
    assigned_to: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # CRM pipeline stage (new_lead -> contacted -> demo_scheduled -> closed_*).
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="new_lead",
                                       server_default="new_lead")

    # AI autopilot. When False (human takeover), the inbound loop stays SILENT —
    # no auto-reply is generated/sent; a human replies. Hand-back flips it True.
    ai_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                             server_default="true")

    __table_args__ = (
        CheckConstraint("state IN ('open', 'closed', 'handoff')", name="state_valid"),
        Index("ix_conversations_org_id", "org_id"),
        Index("ix_conversations_contact_id", "contact_id"),
        Index("ix_conversations_window_expires_at", "window_expires_at"),
    )
