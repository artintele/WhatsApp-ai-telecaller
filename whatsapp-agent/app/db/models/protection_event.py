"""protection_events — audit of inbound-defense actions (rate limit, block, spam, bot).

Phase: 5.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class ProtectionEvent(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "protection_events"

    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # rate_limited|blocklist|spam|bot
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    identifier: Mapped[str | None] = mapped_column(String(128), nullable=True)
    path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1.0")
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_protection_events_kind", "kind"),
        Index("ix_protection_events_occurred_at", "occurred_at"),
    )
