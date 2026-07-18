"""broadcasts — segmented, paced template campaigns.

A broadcast sends an approved template to an audience segment outside the 24h window,
metered by ``send_rate_per_minute`` and the anti-ban gate. The send engine and
per-recipient tracking are Phase 3; this table holds the campaign definition and
aggregate counters.

Phase: 3.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

STATUSES = ("draft", "scheduled", "running", "paused", "completed", "cancelled")


class Broadcast(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "broadcasts"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    vertical: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Broadcasts must use an approved template (sent outside the 24h window).
    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("templates.id", ondelete="RESTRICT"), nullable=False
    )
    # Sending number; rotation may override at send time.
    number_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("numbers.id", ondelete="SET NULL"), nullable=True
    )

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    # Audience filter definition (resolved to recipients at run time). May carry
    # {"category": ..., "vertical": ..., "attributes": {...}}.
    segment: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    # Optional attachment: {"type": image|document|video|link, "url", "filename",
    # "caption", "link_url"} — posters/images/PDFs/links ride the template header.
    media: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    send_rate_per_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Aggregate counters (updated by the engine; per-recipient rows come in Phase 3).
    total_recipients: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # blocked / reported / converted counters (console health rates).
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    delivered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'running', 'paused', 'completed', 'cancelled')",
            name="status_valid",
        ),
    )
