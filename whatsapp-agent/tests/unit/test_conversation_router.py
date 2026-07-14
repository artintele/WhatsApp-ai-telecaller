"""Unit tests for 24h-window tracking + outbound send-mode decisions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services import conversation_router as router
from app.services.conversation_router import SendMode

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_register_inbound_sets_window_to_plus_24h(conversation):
    router.register_inbound(conversation, message_at=T0)
    assert conversation.last_inbound_at == T0
    assert conversation.window_expires_at == T0 + timedelta(hours=24)


def test_register_inbound_reopens_closed_conversation(conversation):
    conversation.state = "closed"
    router.register_inbound(conversation, message_at=T0)
    assert conversation.state == "open"


def test_freeform_allowed_within_window(conversation):
    router.register_inbound(conversation, message_at=T0)
    plan = router.plan_outbound(conversation, now=T0 + timedelta(hours=23))
    assert plan.mode is SendMode.FREEFORM
    assert plan.allows_freeform is True
    assert plan.requires_template is False


def test_flips_to_template_only_after_24h(conversation):
    router.register_inbound(conversation, message_at=T0)
    # One second past the 24h boundary -> template required.
    plan = router.plan_outbound(conversation, now=T0 + timedelta(hours=24, seconds=1))
    assert plan.mode is SendMode.TEMPLATE
    assert plan.requires_template is True
    assert plan.allows_freeform is False


def test_no_window_requires_template(conversation):
    # Never received an inbound -> no window -> template required.
    assert conversation.window_expires_at is None
    plan = router.plan_outbound(conversation, now=T0)
    assert plan.mode is SendMode.TEMPLATE
