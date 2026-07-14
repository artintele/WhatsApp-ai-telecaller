"""lead_assignments — append-only audit of lead routing (who, when, why).

Each assign/reassign/queue action is a row: ``team_member_id`` (null = fallback
queue), ``strategy``, ``reason``, ``status``, ``assigned_at``. ``lead_key`` is the
idempotency key (e.g. the Meta leadgen_id, or the contact id for manual assigns).

Phase: 5.
"""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

STATUSES = ("assigned", "reassigned", "queued", "closed")


class LeadAssignment(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "lead_assignments"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    lead_key: Mapped[str] = mapped_column(String(128), nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    team_member_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("team_members.id", ondelete="SET NULL"), nullable=True
    )

    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="assigned", server_default="assigned")
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    assigned_at: Mapped["DateTime"] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("status IN ('assigned', 'reassigned', 'queued', 'closed')", name="status_valid"),
        Index("ix_lead_assignments_org_id", "org_id"),
        Index("ix_lead_assignments_lead_key", "lead_key"),
    )
