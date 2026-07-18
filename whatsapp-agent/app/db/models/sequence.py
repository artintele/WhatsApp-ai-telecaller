"""sequences + sequence_enrollments — event-driven follow-up drips.

A ``Sequence`` is a reusable definition (its ordered steps live in ``steps`` JSONB);
a ``SequenceEnrollment`` is one contact's progress through it. The drip engine is
Phase 2 — these tables only persist definitions and per-contact state for now.

Phase: 2.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

ENROLLMENT_STATES = ("active", "completed", "paused", "cancelled")


class Sequence(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "sequences"

    # Stable machine key (e.g. 'edu_demo_nurture') plus a human label.
    key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    vertical: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Default audience category this sequence targets (see app/services/audience.py).
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Ordered step definitions: [{offset_hours, channel, template_key/body}, ...].
    steps: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SequenceEnrollment(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "sequence_enrollments"

    sequence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sequences.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )

    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # When the next step is due (driver for the Celery scheduler).
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Appointment-anchored reminders: schedule holds each step's fire time;
    # anchor_at is the appointment the negative offsets count back from.
    anchor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    schedule: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")

    __table_args__ = (
        UniqueConstraint(
            "sequence_id", "contact_id", name="uq_sequence_enrollments_sequence_contact"
        ),
        CheckConstraint(
            "state IN ('active', 'completed', 'paused', 'cancelled')", name="state_valid"
        ),
        Index("ix_sequence_enrollments_next_run_at", "next_run_at"),
    )
