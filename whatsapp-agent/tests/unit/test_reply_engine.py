"""Live inbound RagReplyEngine: grounded reply, escalation, humanized delay."""

from __future__ import annotations

import pytest

from app.agent.reply_engine import RagReplyEngine
from app.api.mock_knowledge import build_mock_knowledge


def _engine(**kw):
    embedder, store = build_mock_knowledge()
    return RagReplyEngine(embedder=embedder, store=store, **kw)


@pytest.mark.asyncio
async def test_grounded_reply_via_responder():
    async def responder(query, chunks, org_id):
        assert org_id == "org-demo" and len(chunks) >= 1  # KB was retrieved
        return "Our course fee is ₹4,999 — want a free demo?"

    res = await _engine(responder=responder).answer("course fee", org_id="org-demo",
                                                     contact=None, conversation=None)
    assert res.handoff is False and "₹4,999" in res.reply


@pytest.mark.asyncio
async def test_frustration_escalates_to_human_silently():
    res = await _engine().answer("this is a fraud, terrible service", org_id="org-demo",
                                 contact=None, conversation=None)
    assert res.handoff is True and res.escalate is True and res.reply == ""
    assert res.reason.startswith("emotion:")


@pytest.mark.asyncio
async def test_fallback_grounded_summary_without_llm():
    # No responder (no LLM key) -> deterministic grounded summary from the top chunk.
    res = await _engine().answer("course fee", org_id="org-demo", contact=None, conversation=None)
    assert res.handoff is False and res.reply.startswith("Based on our information:")


@pytest.mark.asyncio
async def test_provider_failure_hands_off_instead_of_crashing():
    async def boom(query, chunks, org_id):
        raise RuntimeError("gemini 401")

    res = await _engine(responder=boom).answer("course fee", org_id="org-demo",
                                               contact=None, conversation=None)
    assert res.handoff is True and res.reply == "" and res.reason.startswith("ai_error:")


@pytest.mark.asyncio
async def test_humanized_delay_is_applied():
    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)

    eng = _engine(profiles=lambda: {"org-demo": {"ai_reply_delay_seconds": 3}}, sleep=fake_sleep)
    await eng.answer("course fee", org_id="org-demo", contact=None, conversation=None)
    assert slept == [3]  # paused 3s before replying

    # No delay configured -> no sleep.
    slept.clear()
    eng2 = _engine(profiles=lambda: {}, sleep=fake_sleep)
    await eng2.answer("course fee", org_id="org-demo", contact=None, conversation=None)
    assert slept == []
