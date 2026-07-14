"""quality_events — the delivered/read/blocked/reported feedback loop.

Append-style log of quality signals from BSP status callbacks and quality-rating
polls. The anti-ban gate reads these to throttle automatically. Each row may point
at the number, contact, and/or message it concerns.

Phase: 1.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPKMixin

EVENT_TYPES = (
    "delivered",
    "read",
    "blocked",
    "reported",
    "failed",
    "quality_update",
    "tier_change",
)


class QualityEvent(UUIDPKMixin, Base):
    __tablename__ = "quality_events"

    number_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("numbers.id", ondelete="SET NULL"), nullable=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )

    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # Transition context for rating/tier changes, e.g. 'GREEN' -> 'YELLOW'.
    old_value: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('delivered', 'read', 'blocked', 'reported', 'failed', "
            "'quality_update', 'tier_change')",
            name="event_type_valid",
        ),
        Index("ix_quality_events_number_id", "number_id"),
        Index("ix_quality_events_event_type", "event_type"),
    )
