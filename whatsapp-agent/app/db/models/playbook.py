"""playbooks + playbook_runs — event-anchored, multi-party follow-up automations.

A ``Playbook`` is a reusable definition: a trigger event plus party tracks (its
ordered, timed steps per role live in ``tracks`` JSONB). A ``PlaybookRun`` is one
instantiation — the resolved parties and the concrete scheduled timeline produced
when the event fired.

Phase: playbooks foundation.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class Playbook(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "playbooks"

    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Trigger event key (see app/playbooks/engine.py EVENTS).
    trigger_event: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    # Party tracks: [{role, steps:[{offset_hours, anchor, text|template_name, ...}]}].
    tracks: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlaybookRun(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "playbook_runs"

    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    playbook_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("playbooks.id", ondelete="CASCADE"), nullable=False
    )
    trigger_event: Mapped[str] = mapped_column(String(48), nullable=False)
    # Run lifecycle: 'active' while items remain to send, 'completed' when all sent/skipped.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    # The anchor the negative offsets counted back from (e.g. the appointment time).
    anchor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Resolved parties: {role: {label, wa_id, contact_id}}.
    parties: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    # Expanded scheduled sends (one row per party+step), ISO send times.
    timeline: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
