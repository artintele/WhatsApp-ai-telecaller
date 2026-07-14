"""consent_events — APPEND-ONLY ledger of every consent change.

This table is the legal source of truth for opt-in / opt-out under DPDP. Rows are
**immutable**: a DB trigger (added in the Alembic baseline) raises on any UPDATE or
DELETE. State changes are expressed by appending a new event, never by editing one.
There is therefore no ``updated_at`` here.

Phase: 1.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPKMixin

EVENT_TYPES = ("opt_in", "opt_out", "stop", "resubscribe", "dnd_scrub")


class ConsentEvent(UUIDPKMixin, Base):
    __tablename__ = "consent_events"

    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("contacts.id", ondelete="RESTRICT"),
        nullable=False,
    )

    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # How the change was captured: 'whatsapp_inbound', 'website_form', 'import', ...
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    # Legal basis recorded for the event (DPDP), e.g. 'explicit_consent'.
    legal_basis: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Raw trigger, e.g. the inbound "STOP" text or the form id.
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    context: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    # When the consent action actually happened (may differ from row insert time).
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Insert time only. Immutable — no updated_at by design.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('opt_in', 'opt_out', 'stop', 'resubscribe', 'dnd_scrub')",
            name="event_type_valid",
        ),
        Index("ix_consent_events_contact_id", "contact_id"),
    )
