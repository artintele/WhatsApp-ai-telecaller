"""MOCK-only simulation endpoints to drive live dashboard behaviors.

Mounted only when ``settings.bsp_provider == "mock"``. Each simulator mutates the
in-memory state and publishes the matching WebSocket event so the dashboard updates
live: an inbound message, a per-number quality dip, and a broadcast block-rate spike.

Phase: 4 (dev/demo only).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_automation_engine, get_hub, get_playground, get_repo, require_admin
from app.api.schemas import (
    BroadcastOut,
    MessageOut,
    NumberOut,
    OperatorOut,
    SimulateInboundRequest,
)

router = APIRouter(tags=["mock"])

# Keywords that read as "I want to talk to a human" -> whatsapp_intent(intent=support).
# A demo seam; production derives the intent from the message classifier.
_SUPPORT_KEYWORDS = ("support", "agent", "human", "callback", "call me", "talk to", "representative")


@router.post("/mock/conversations/{conv_id}/inbound", response_model=MessageOut)
async def simulate_inbound(conv_id: str, body: SimulateInboundRequest, repo=Depends(get_repo),
                           hub=Depends(get_hub), operator: OperatorOut = Depends(require_admin),
                           automations=Depends(get_automation_engine)):
    message = repo.simulate_inbound(conv_id, body.text, org_id=operator.org_id)
    if message is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("message", {"conversation_id": conv_id, **message})

    # Fire whatsapp_intent off the classified inbound. intent comes from the classifier
    # ("support" keywords win), and is_existing marks a returning contact (prior history)
    # so the existing-customer upsell pack can match. Fired when there's something to act
    # on (a support ask or a known customer), keeping normal new-lead chatter quiet.
    from app.rag.classify import classify

    is_support = any(kw in body.text.lower() for kw in _SUPPORT_KEYWORDS)
    is_buy = bool((message.get("buy_intent") or {}).get("is_buy_intent"))
    conv = repo.get_conversation(conv_id, org_id=operator.org_id)
    is_existing = bool(conv and len(conv.get("messages", [])) > 1)  # had history before this msg
    if is_support or is_existing or is_buy:
        contact_id = conv["contact_id"] if conv else None
        automations.dispatch(operator.org_id, "whatsapp_intent", {
            "conv_id": conv_id, "contact_id": contact_id,
            "phone": repo.get_contact_phone(operator.org_id, contact_id),
            # buy-intent outranks the generic classifier label: a booking-grade
            # message is what packs key their confirm-call automations on.
            "intent": "buy_intent" if is_buy else ("support" if is_support else classify(body.text).intent),
            "is_existing": is_existing,
        })

    # AI auto-reply: when the thread is on autopilot (AI on, not handed to a human —
    # a hot lead escalates to handoff and the AI stays silent), generate a grounded
    # reply with the same brain as the Playground and post it back over the socket.
    # Frustration/distress escalates to a human, so the AI stays silent there too.
    on_autopilot = conv and conv.get("ai_enabled", True) and conv.get("state") != "handoff"
    if on_autopilot and not classify(body.text).escalate:
        try:
            # Prior turns (excluding the just-recorded inbound) give the AI memory of the
            # thread, so it doesn't re-greet or re-ask. inbound -> user, outbound -> assistant.
            prior = (conv.get("messages") or [])[:-1]
            history = [{"role": "user" if m.get("direction") == "inbound" else "assistant",
                        "content": m.get("body") or ""} for m in prior if m.get("body")]
            res = await get_playground().chat(org_id=operator.org_id, text=body.text,
                                              history=history[-12:])
            out = repo.record_channel_message(conv_id, channel="whatsapp", direction="outbound",
                                              body=res.reply, sent_by="agent_ai", org_id=operator.org_id)
            if out is not None:
                await hub.publish("message", {"conversation_id": conv_id, **out})
        except Exception:  # a provider hiccup must never fail the simulate endpoint
            pass
    return message


@router.post("/mock/numbers/{number_id}/quality-dip", response_model=NumberOut)
async def simulate_quality_dip(number_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                               _: OperatorOut = Depends(require_admin)):
    number = repo.simulate_quality_dip(number_id)
    if number is None:
        raise HTTPException(status_code=404, detail="number not found")
    await hub.publish("number_update", {"id": number_id, "status": "paused", "quality_rating": "RED"})
    return number


@router.post("/mock/broadcasts/{broadcast_id}/block-spike", response_model=BroadcastOut)
async def simulate_block_spike(broadcast_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                               _: OperatorOut = Depends(require_admin)):
    broadcast = repo.simulate_block_spike(broadcast_id)
    if broadcast is None:
        raise HTTPException(status_code=404, detail="broadcast not found")
    await hub.publish("broadcast_update", {"id": broadcast_id, "status": "paused"})
    return broadcast
