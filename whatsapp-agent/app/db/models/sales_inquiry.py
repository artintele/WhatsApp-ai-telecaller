"""sales_inquiries — a logged buy-intent signal.

Created automatically when the sales agent detects buy-intent above threshold:
which contact, in which conversation, for which product, with what intent score and
language. Mirrors the CRM record the agent also writes.

Phase: 5.
"""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

STATUSES = ("new", "qualified", "won", "lost")


class SalesInquiry(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "sales_inquiries"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )

    intent_score: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="new", server_default="new")
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('new', 'qualified', 'won', 'lost')", name="status_valid"),
        Index("ix_sales_inquiries_org_id", "org_id"),
        Index("ix_sales_inquiries_contact_id", "contact_id"),
    )
