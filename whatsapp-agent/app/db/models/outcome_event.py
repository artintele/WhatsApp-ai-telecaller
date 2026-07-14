"""outcome_events — billable outcomes (Wedge A: sell outcomes, not minutes).

Append-only, org-scoped record of value-bearing events (booked demo, qualified
lead, recovered payment, conversion) attributed from lead.intent / sales / sequencer
signals. ``idempotency_key`` makes recording safe to retry.

Phase: 5 (Stage 1).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

TYPES = ("booked_demo", "qualified_lead", "recovered_payment", "conversion")


class OutcomeEvent(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "outcome_events"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )

    type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (
        CheckConstraint(
            "type IN ('booked_demo', 'qualified_lead', 'recovered_payment', 'conversion')",
            name="type_valid",
        ),
        UniqueConstraint("idempotency_key", name="uq_outcome_events_idempotency_key"),
        Index("ix_outcome_events_org_id", "org_id"),
        Index("ix_outcome_events_type", "type"),
    )
