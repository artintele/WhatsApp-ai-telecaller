"""automations voice vocab

Widen the when_event / then_action CHECK constraints to admit the voice triggers
(call_completed, voice_intent) and actions (place_call, request_callback) — Phase 7
Stage 3.

Revision ID: 0015
Revises: 0014
Create Date: 2026-06-28
"""
from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_WHEN_OLD = "when_event IN ('new_lead', 'meta_lead', 'stage_changed', 'sequence_ended')"
_WHEN_NEW = ("when_event IN ('new_lead', 'meta_lead', 'stage_changed', 'sequence_ended', "
            "'call_completed', 'voice_intent')")
_THEN_OLD = "then_action IN ('start_sequence', 'move_stage', 'stop_sequence')"
_THEN_NEW = ("then_action IN ('start_sequence', 'move_stage', 'stop_sequence', "
            "'place_call', 'request_callback')")


def _swap(name: str, condition: str) -> None:
    op.drop_constraint(name, "automations", type_="check")
    op.create_check_constraint(name, "automations", condition)


def upgrade() -> None:
    _swap("ck_automations_when_event_valid", _WHEN_NEW)
    _swap("ck_automations_then_action_valid", _THEN_NEW)


def downgrade() -> None:
    _swap("ck_automations_when_event_valid", _WHEN_OLD)
    _swap("ck_automations_then_action_valid", _THEN_OLD)
