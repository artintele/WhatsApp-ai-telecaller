"""automations match_conditions + whatsapp_intent

Scenario packs (Phase 7 Stage 4): add an optional equality filter (match_conditions)
so a rule can fire only on a specific event shape (e.g. disposition=appointment_booked),
and widen when_event to admit the whatsapp_intent trigger.

Revision ID: 0016
Revises: 0015
Create Date: 2026-06-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_WHEN_OLD = ("when_event IN ('new_lead', 'meta_lead', 'stage_changed', 'sequence_ended', "
            "'call_completed', 'voice_intent')")
_WHEN_NEW = ("when_event IN ('new_lead', 'meta_lead', 'stage_changed', 'sequence_ended', "
            "'call_completed', 'voice_intent', 'whatsapp_intent')")


def upgrade() -> None:
    op.add_column(
        "automations",
        sa.Column("match_conditions", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
    )
    op.drop_constraint("ck_automations_when_event_valid", "automations", type_="check")
    op.create_check_constraint("ck_automations_when_event_valid", "automations", _WHEN_NEW)


def downgrade() -> None:
    op.drop_constraint("ck_automations_when_event_valid", "automations", type_="check")
    op.create_check_constraint("ck_automations_when_event_valid", "automations", _WHEN_OLD)
    op.drop_column("automations", "match_conditions")
