"""Channels: configured channel capabilities + a channel-decision preview (org-scoped).

Read-only and additive — lets the operator console show which channels are wired and
explain *why* the brain would pick a given channel for a hypothetical moment, without
sending anything. The live send path stays in the orchestrator + anti-ban gate.

Phase: 5 (Stage 2 — Wedge B).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends

from app.api.deps import get_channel_orchestrator, require_operator
from app.api.schemas import OperatorOut
from app.channels.policy import ChannelContext

router = APIRouter(tags=["channels"])


class ChannelPreviewIn(BaseModel):
    text: str | None = Field(default=None, description="Sample inbound text to classify")
    contactable: bool = True
    whatsapp_window_open: bool = False
    whatsapp_healthy: bool = True
    whatsapp_quality: str = "GREEN"
    has_template: bool = False


@router.get("/channels")
def list_channels(operator: OperatorOut = Depends(require_operator)):
    """Channels configured for this org, with their capabilities."""
    orch = get_channel_orchestrator()
    out = []
    for ch in sorted(orch.available, key=lambda c: c.value):
        cap = orch._adapters[ch].capability  # capability is static, safe to read
        out.append({
            "channel": cap.channel.value,
            "rich_media": cap.rich_media,
            "supports_freeform": cap.supports_freeform,
            "supports_template": cap.supports_template,
            "requires_open_window": cap.requires_open_window,
            "intrusiveness": cap.intrusiveness,
            "relative_cost": cap.relative_cost,
        })
    return {"org_id": operator.org_id, "channels": out}


@router.post("/channels/preview")
def preview_decision(body: ChannelPreviewIn, operator: OperatorOut = Depends(require_operator)):
    """Run the selection policy for a hypothetical moment and explain the ranking."""
    from app.rag.classify import classify

    orch = get_channel_orchestrator()
    cls = classify(body.text)
    ctx = ChannelContext(
        org_id=operator.org_id,
        contactable=body.contactable,
        available=orch.available,
        whatsapp_window_open=body.whatsapp_window_open,
        whatsapp_healthy=body.whatsapp_healthy,
        whatsapp_quality=body.whatsapp_quality,
        has_template=body.has_template,
        emotion=cls.emotion.value,
        intent=cls.intent,
        escalate=cls.escalate,
    )
    decision = orch._policy.select(ctx)
    return {
        "org_id": operator.org_id,
        "emotion": ctx.emotion,
        "intent": ctx.intent,
        "channel": decision.channel.value if decision.channel else None,
        "reason": decision.reason,
        "fallback": decision.fallback,
        "escalate_to_human": decision.escalate_to_human,
        "ranked": [{"channel": r.channel.value, "score": r.score, "reason": r.reason}
                   for r in decision.ranked],
    }
