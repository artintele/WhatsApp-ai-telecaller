"""Stage 2 (Wedge B): channel adapters + selection policy + orchestrator fallback."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.bsp.base import MessagingTier, QualityRating
from app.bsp.providers.mock import MockBSP
from app.channels import (
    Channel,
    ChannelContext,
    ChannelOrchestrator,
    ChannelSelectionPolicy,
    DeliveryRequest,
    MockSmsTransport,
    MockVoiceTransport,
    SmsAdapter,
    VoiceAdapter,
    WhatsAppAdapter,
)
from app.utils.time_windows import utcnow, window_expiry

ALL = frozenset({Channel.WHATSAPP, Channel.SMS, Channel.VOICE})


def _ctx(**kw):
    base = dict(org_id="org-a", contactable=True, available=ALL)
    base.update(kw)
    return ChannelContext(**base)


# --- policy ------------------------------------------------------------------

def test_healthy_in_window_prefers_whatsapp():
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=True))
    assert d.channel is Channel.WHATSAPP and not d.fallback


def test_cooling_number_falls_back_to_sms():
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=True, whatsapp_healthy=False))
    assert d.channel is Channel.SMS and d.fallback
    assert "cooling" in d.reason


def test_closed_window_no_template_falls_back():
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=False, has_template=False))
    assert d.channel is Channel.SMS and d.fallback


def test_closed_window_with_template_keeps_whatsapp():
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=False, has_template=True))
    assert d.channel is Channel.WHATSAPP and not d.fallback


def test_distress_escalates_to_voice_and_flags_human():
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=True, emotion="distress", escalate=True))
    assert d.channel is Channel.VOICE and d.escalate_to_human


def test_high_purchase_intent_keeps_healthy_whatsapp():
    # A ringing phone shouldn't interrupt a working WhatsApp thread.
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=True, intent="purchase"))
    assert d.channel is Channel.WHATSAPP and not d.escalate_to_human


def test_high_purchase_intent_elevates_voice_over_sms_fallback():
    # WhatsApp scored out (closed window, no template) -> closing call beats SMS.
    d = ChannelSelectionPolicy().select(_ctx(whatsapp_window_open=False, has_template=False, intent="purchase"))
    assert d.channel is Channel.VOICE and d.fallback


def test_not_contactable_picks_no_channel():
    d = ChannelSelectionPolicy().select(_ctx(contactable=False, whatsapp_window_open=True))
    assert d.channel is None


def test_voice_unavailable_escalation_uses_remaining_channels():
    d = ChannelSelectionPolicy().select(
        _ctx(available=frozenset({Channel.WHATSAPP, Channel.SMS}),
             whatsapp_window_open=True, emotion="frustrated", escalate=True))
    assert d.channel is Channel.WHATSAPP and d.escalate_to_human  # no voice configured


# --- adapters ----------------------------------------------------------------

@pytest.mark.asyncio
async def test_sms_adapter_discloses_ai():
    t = MockSmsTransport()
    res = await SmsAdapter(t, org_name="Artintele").deliver(DeliveryRequest(to="+91", text="Hi"))
    assert res.ok and res.channel is Channel.SMS
    assert t.sent[0]["text"].startswith("This is an AI assistant from Artintele.")


@pytest.mark.asyncio
async def test_voice_adapter_queues_call():
    t = MockVoiceTransport()
    res = await VoiceAdapter(t).deliver(DeliveryRequest(to="+91", text="Call script"))
    assert res.channel is Channel.VOICE and res.status == "queued" and t.calls


@pytest.mark.asyncio
async def test_whatsapp_adapter_routes_through_gate():
    contact = SimpleNamespace(wa_id="+91", is_opted_in=True, is_unsubscribed=False)
    convo = SimpleNamespace(window_expires_at=window_expiry(utcnow()), state="open")
    res = await WhatsAppAdapter(MockBSP()).deliver(
        DeliveryRequest(to="+91", text="hello", contact=contact, conversation=convo))
    assert res.ok and res.channel is Channel.WHATSAPP and res.message_id


# --- orchestrator ------------------------------------------------------------

def _orch(quality_watch=None):
    return ChannelOrchestrator(
        {Channel.WHATSAPP: WhatsAppAdapter(MockBSP()),
         Channel.SMS: SmsAdapter(MockSmsTransport()),
         Channel.VOICE: VoiceAdapter(MockVoiceTransport())},
        quality_watch=quality_watch,
    )


@pytest.mark.asyncio
async def test_orchestrator_delivers_whatsapp_in_window():
    contact = SimpleNamespace(wa_id="+91", is_opted_in=True, is_unsubscribed=False)
    convo = SimpleNamespace(window_expires_at=window_expiry(utcnow()), state="open")
    out = await _orch().orchestrate(org_id="org-a", contact=contact, conversation=convo, text="hi")
    assert out.decision.channel is Channel.WHATSAPP and out.delivery.ok


@pytest.mark.asyncio
async def test_orchestrator_falls_back_to_sms_when_number_cooling():
    class _Cooling:
        def is_healthy(self):
            return False

        def current(self):
            return SimpleNamespace(quality=QualityRating.RED, tier=MessagingTier.TIER_1K)

    contact = SimpleNamespace(wa_id="+91", is_opted_in=True, is_unsubscribed=False)
    convo = SimpleNamespace(window_expires_at=window_expiry(utcnow()), state="open")
    out = await _orch(quality_watch=_Cooling()).orchestrate(
        org_id="org-a", contact=contact, conversation=convo, text="hi")
    assert out.decision.channel is Channel.SMS and out.decision.fallback
    assert out.delivery.channel is Channel.SMS and out.delivery.ok


@pytest.mark.asyncio
async def test_orchestrator_suppresses_when_not_contactable():
    contact = SimpleNamespace(wa_id="+91", is_opted_in=False, is_unsubscribed=True)
    convo = SimpleNamespace(window_expires_at=window_expiry(utcnow()), state="open")
    out = await _orch().orchestrate(org_id="org-a", contact=contact, conversation=convo, text="hi")
    assert out.decision.channel is None and out.delivery is None
