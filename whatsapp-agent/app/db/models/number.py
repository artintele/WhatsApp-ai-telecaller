"""numbers — the pool of sending phone numbers (warm-up / rotation).

Tracks Meta's per-number messaging quality rating and limit tier plus local
warm-up state. The rotation/warm-up *logic* is Phase 2/3; the table exists now so
conversations and quality_events can reference a number from day one.

Phase: 2.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

STATUSES = ("active", "warming", "paused", "restricted", "disabled")
QUALITY_RATINGS = ("GREEN", "YELLOW", "RED", "UNKNOWN")


class Number(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "numbers"

    # Meta phone-number id and the WhatsApp Business Account it belongs to.
    phone_number_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    waba_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    vertical: Mapped[str | None] = mapped_column(String(32), nullable=True)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="warming")
    # Meta messaging quality rating and limit tier (e.g. 'TIER_1K').
    quality_rating: Mapped[str] = mapped_column(String(16), nullable=False, default="UNKNOWN")
    messaging_limit_tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Current local daily send cap during warm-up.
    daily_send_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warmup_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'warming', 'paused', 'restricted', 'disabled')",
            name="status_valid",
        ),
        CheckConstraint(
            "quality_rating IN ('GREEN', 'YELLOW', 'RED', 'UNKNOWN')",
            name="quality_rating_valid",
        ),
    )
