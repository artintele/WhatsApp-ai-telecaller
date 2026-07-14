"""automations — Smart Triggers (When→Then), org-scoped.

The production home for :class:`app.automation.engine.Automation`. The operator
console currently runs on the in-memory store; this table is the schema a
DB-backed store persists to (``when``/``then`` map to ``when_event``/``then_action``
since ``WHEN``/``TRIGGER`` are reserved SQL words). ``params`` carries the action
argument (e.g. ``{"sequence_key": ...}`` / ``{"stage": ...}``).

Phase: 5.
"""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

TRIGGERS = ("new_lead", "meta_lead", "stage_changed", "sequence_ended",
            "call_completed", "voice_intent", "whatsapp_intent")
ACTIONS = ("start_sequence", "move_stage", "stop_sequence", "place_call", "request_callback")


class Automation(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "automations"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    when_event: Mapped[str] = mapped_column(String(32), nullable=False)   # one of TRIGGERS
    then_action: Mapped[str] = mapped_column(String(32), nullable=False)  # one of ACTIONS
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    # Optional equality filter on the event context (e.g. {"disposition": "appointment_booked"}).
    match_conditions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (
        CheckConstraint(
            "when_event IN ('new_lead', 'meta_lead', 'stage_changed', 'sequence_ended', "
            "'call_completed', 'voice_intent', 'whatsapp_intent')",
            name="when_event_valid",
        ),
        CheckConstraint(
            "then_action IN ('start_sequence', 'move_stage', 'stop_sequence', "
            "'place_call', 'request_callback')",
            name="then_action_valid",
        ),
        Index("ix_automations_org_id", "org_id"),
    )
