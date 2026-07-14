"""Signed inbound webhook from the separate voice-agent repo (Voice -> WA).

POST /api/webhooks/voice — HMAC-verified, idempotent, rate-limited (the ``/api``
prefix is covered by the protection middleware). Accepts ``call.completed`` and
``callback_requested``; resolves the contact+conversation by (phone, org) and drops
a voice message on the shared timeline so a follow-up can reference it.

Trigger dispatch (firing Smart Triggers off these events) is added in Stage 3 —
this stage establishes the transport, trust, and timeline write.

Phase: 7 (Stage 2).
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import get_automation_engine, get_repo, get_voice_idempotency
from app.core.config import Settings, get_settings
from app.core.security import verify_voice_signature
from app.integrations.voice_bridge import parse_event

router = APIRouter(tags=["voice"])


def _timeline_summary(event_type: str, data: dict) -> str:
    """A short, human-readable line for the conversation timeline."""
    if data.get("transcript_summary"):
        return str(data["transcript_summary"])
    if event_type == "call.completed":
        bits = [f"Call {data.get('outcome', 'completed')}"]
        if data.get("disposition"):
            bits.append(f"· {data['disposition']}")
        if data.get("duration_seconds") is not None:
            bits.append(f"· {data['duration_seconds']}s")
        return " ".join(bits)
    reason = data.get("reason") or data.get("context") or "no reason given"
    return f"Callback requested: {reason}"


@router.post("/voice")
async def receive_voice(
    request: Request,
    settings: Settings = Depends(get_settings),
    repo=Depends(get_repo),
    idem=Depends(get_voice_idempotency),
    automations=Depends(get_automation_engine),
):
    raw = await request.body()
    # 1. Trust: HMAC over the raw body. Fail-closed if the secret is unset.
    if not verify_voice_signature(raw, request.headers.get("X-Voice-Signature-256"),
                                  settings.voice_webhook_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid signature")

    # 2. Validate the envelope (contract v1.0).
    try:
        event = parse_event(json.loads(raw or b"{}"))
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # 3. Idempotency: a redelivered event_id is a no-op (200, not an error).
    if idem.is_duplicate(event.event_id):
        return {"status": "duplicate", "event_id": event.event_id}

    # 4. Identity + unified timeline: resolve one contact+conversation per (phone, org).
    phone = event.data.get("phone")
    res = repo.resolve_contact_conversation(event.org_id, phone)
    if res is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="phone is required")

    agent = event.data.get("agent", "ai")  # disclosed-AI provenance on the timeline
    repo.record_channel_message(
        res["conversation_id"], channel="voice", direction="inbound",
        body=_timeline_summary(event.event_type, event.data),
        sent_by=f"voice_{agent}", org_id=event.org_id,
    )

    # 5. Fire Smart Triggers off the voice event. Context carries everything an action
    #    might need (sequence enrol by contact, stage move by conv, recap call by phone).
    d = event.data
    ctx = {
        "conv_id": res["conversation_id"], "contact_id": res["contact_id"], "phone": d.get("phone"),
        "disposition": d.get("disposition"), "intent": d.get("intent"),
        "structured": d.get("structured", {}),
        "summary": _timeline_summary(event.event_type, d),
    }
    fired: list[dict] = []
    if event.event_type == "call.completed":
        fired += automations.dispatch(event.org_id, "call_completed", ctx)
        if d.get("intent") or d.get("disposition"):
            fired += automations.dispatch(event.org_id, "voice_intent", ctx)
    elif event.event_type == "callback_requested" and res["created"]:
        # A brand-new lead captured on a call -> reuse the new_lead playbook.
        fired += automations.dispatch(event.org_id, "new_lead", ctx)

    return {
        "status": "ok",
        "event_type": event.event_type,
        "event_id": event.event_id,
        "contact_id": res["contact_id"],
        "conversation_id": res["conversation_id"],
        "created_contact": res["created"],
        "automations_fired": fired,
    }
