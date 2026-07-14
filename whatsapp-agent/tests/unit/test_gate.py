"""Unit tests for the outbound anti-ban gate."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from app.antiban.gate import Disposition, OutboundRequest, send_outbound
from app.antiban.pacing import StubPacer
from app.bsp.providers.mock import MockBSP
from app.services import conversation_router as router
from app.services.conversation_router import SendMode

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _open_window(conversation):
    router.register_inbound(conversation, message_at=T0)
    return conversation


async def test_non_consented_contact_suppressed_and_never_sent(contact, conversation, caplog):
    # contact fixture defaults to is_opted_in=False -> not contactable.
    _open_window(conversation)
    bsp = MockBSP()
    req = OutboundRequest(contact=contact, conversation=conversation, text="hi", now=T0 + timedelta(hours=1))

    with caplog.at_level(logging.WARNING, logger="antiban.gate"):
        result = await send_outbound(req, bsp=bsp)

    assert result.disposition is Disposition.SUPPRESSED
    assert result.blocked_by == "consent"
    assert bsp.sent == []  # never sent
    assert any("outbound.suppressed" in rec.message and "consent" in rec.getMessage() for rec in caplog.records)


async def test_freeform_sent_within_window(contact, conversation):
    contact.is_opted_in = True
    _open_window(conversation)
    bsp = MockBSP()
    req = OutboundRequest(contact=contact, conversation=conversation, text="namaste", now=T0 + timedelta(hours=1))

    result = await send_outbound(req, bsp=bsp)

    assert result.disposition is Disposition.SENT
    assert result.send_mode is SendMode.FREEFORM
    assert result.send_result.message_id is not None
    assert len(bsp.sent) == 1 and bsp.sent[0]["type"] == "text"
    # stage order is exactly the gauntlet
    assert [s.stage for s in result.stages] == ["consent", "window", "quality", "pacing", "template_hygiene"]


async def test_template_sent_outside_window(contact, conversation):
    contact.is_opted_in = True
    _open_window(conversation)
    bsp = MockBSP()
    req = OutboundRequest(
        contact=contact, conversation=conversation,
        intent="reminder", template_name="demo_reminder", template_language="en",
        now=T0 + timedelta(hours=25),  # window closed
    )

    result = await send_outbound(req, bsp=bsp)

    assert result.disposition is Disposition.SENT
    assert result.send_mode is SendMode.TEMPLATE
    assert bsp.sent[0]["type"] == "template"


async def test_window_closed_no_template_suppressed(contact, conversation):
    contact.is_opted_in = True
    _open_window(conversation)
    bsp = MockBSP()
    req = OutboundRequest(contact=contact, conversation=conversation, text="late reply", now=T0 + timedelta(hours=25))

    result = await send_outbound(req, bsp=bsp)

    assert result.disposition is Disposition.SUPPRESSED
    assert result.blocked_by == "window"
    assert bsp.sent == []


async def test_pacing_cap_suppresses_second_send(contact, conversation):
    contact.is_opted_in = True
    _open_window(conversation)
    bsp = MockBSP()
    pacer = StubPacer(per_contact_cap=1)
    req = OutboundRequest(contact=contact, conversation=conversation, text="one", now=T0 + timedelta(hours=1))

    first = await send_outbound(req, bsp=bsp, pacer=pacer)
    second = await send_outbound(req, bsp=bsp, pacer=pacer)

    assert first.disposition is Disposition.SENT
    assert second.disposition is Disposition.SUPPRESSED
    assert second.blocked_by == "pacing"
    assert len(bsp.sent) == 1  # only the first got through
