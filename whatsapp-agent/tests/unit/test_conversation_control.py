"""AI-pause agrees across the operator console and the live inbound path.

Both sides share one ConversationControl keyed by (org_id, wa_id). Seeded contact c1
(conv1, org-demo) has wa_id 919812345670 — the same number the inbound path uses — so a
pause from either side is honored by the other.
"""

from __future__ import annotations

from app.api.mock_data import MockOperatorRepository
from app.bsp.providers.mock import MockBSP
from app.services.conversation_control import ConversationControl
from app.services.inbound import InboundProcessor, InMemoryInboundRepo, MockReplyEngine

WA = "919812345670"  # c1 / conv1


def _inbound(control):
    bsp = MockBSP()
    proc = InboundProcessor(repo=InMemoryInboundRepo(), bsp=bsp, reply_engine=MockReplyEngine(),
                            org_resolver=lambda pn: "org-demo", control=control)
    return proc, bsp


def _msg(text="hi", wamid="wamid.cc"):
    return {"phone_number_id": "PN1", "from": WA, "id": wamid, "type": "text", "text": text, "name": "Asha"}


def _echo(text="on it", wamid="wamid.cc-echo"):
    return {"phone_number_id": "PN1", "to": WA, "from": "PN1", "id": wamid, "type": "text", "text": text}


async def test_operator_takeover_silences_live_inbound_path():
    control = ConversationControl()
    repo = MockOperatorRepository(control=control)
    proc, bsp = _inbound(control)

    # Operator takes over in the console...
    repo.takeover("conv1", "alice", org_id="org-demo")
    # ...the live inbound loop (a separate store) now stays silent for that customer.
    res = await proc.handle_message(_msg())
    assert res["action"] == "ai_paused" and bsp.sent == []

    # Hand back -> AI resumes on the live path.
    repo.handback("conv1", org_id="org-demo")
    res = await proc.handle_message(_msg(wamid="wamid.cc2"))
    assert res["action"] == "replied" and len(bsp.sent) == 1


async def test_business_app_echo_pause_is_visible_in_console():
    control = ConversationControl()
    repo = MockOperatorRepository(control=control)
    proc, _ = _inbound(control)

    # Owner replies from the WhatsApp Business app (live path)...
    await proc.handle_echo(_echo())
    # ...and the console reflects the AI as paused for that conversation.
    assert repo.get_conversation("conv1", org_id="org-demo")["ai_enabled"] is False


async def test_console_ai_toggle_agrees_with_live_path():
    control = ConversationControl()
    repo = MockOperatorRepository(control=control)
    proc, bsp = _inbound(control)

    repo.set_ai("conv1", False, org_id="org-demo")
    assert (await proc.handle_message(_msg()))["action"] == "ai_paused"
    repo.set_ai("conv1", True, org_id="org-demo")
    assert (await proc.handle_message(_msg(wamid="wamid.cc3")))["action"] == "replied"


def test_source_aware_resume_preserves_other_holders():
    # #6: a console hand-back (resume by=operator) must NOT clear a live business-app
    # takeover; the AI stays paused until the app holder also releases (or its TTL lapses).
    c = ConversationControl()
    c.pause("o", "w", by="whatsapp_app")
    c.pause("o", "w", by="operator")
    assert not c.is_ai_enabled("o", "w")
    c.resume("o", "w", by="operator")        # operator hands back...
    assert not c.is_ai_enabled("o", "w")     # ...but the app still owns it -> still paused
    c.resume("o", "w", by="whatsapp_app")
    assert c.is_ai_enabled("o", "w")         # all holders released -> AI back on


def test_ttl_holder_expires():
    # #2: an app takeover with a TTL auto-clears, so a one-off app reply doesn't silence
    # the AI forever.
    import time

    c = ConversationControl()
    c.pause("o", "w", by="whatsapp_app", ttl_seconds=-1)  # already expired
    assert c.is_ai_enabled("o", "w") is True
    c.pause("o", "w", by="whatsapp_app", ttl_seconds=60)
    assert c.is_ai_enabled("o", "w") is False and time.time() > 0
