"""Conversations: list, detail, human takeover, and operator reply (org-scoped).

Phase: 5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_automation_engine, get_hub, get_repo, require_operator
from app.api.schemas import (
    AiToggleRequest,
    AssignMemberRequest,
    ConversationDetail,
    ConversationSummary,
    OperatorOut,
    ReplyRequest,
    ReplyResult,
    StageRequest,
    TypingRequest,
)

router = APIRouter(tags=["conversations"])

# CRM pipeline stages a conversation/lead can sit in.
STAGES = ("new_lead", "contacted", "demo_scheduled", "closed_won", "closed_lost", "ignored")


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(status: str | None = None, vertical: str | None = None, limit: int = 50,
                       repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_conversations(org_id=operator.org_id, status=status, vertical=vertical, limit=limit)


@router.get("/conversations/{conv_id}", response_model=ConversationDetail)
def get_conversation(conv_id: str, repo=Depends(get_repo),
                     operator: OperatorOut = Depends(require_operator)):
    data = repo.get_conversation(conv_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return data


@router.post("/conversations/{conv_id}/takeover", response_model=ConversationDetail)
async def takeover(conv_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                   operator: OperatorOut = Depends(require_operator)):
    data = repo.takeover(conv_id, operator.username, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("conversation_update", {"id": conv_id, "state": "handoff",
                                              "assigned_to": operator.username})
    return data


@router.post("/conversations/{conv_id}/reply", response_model=ReplyResult)
async def reply(conv_id: str, body: ReplyRequest, repo=Depends(get_repo), hub=Depends(get_hub),
                operator: OperatorOut = Depends(require_operator)):
    result = await repo.post_reply(
        conv_id, body.text, operator.username, org_id=operator.org_id, kind=body.kind,
        media_url=body.media_url, amount=body.amount, description=body.description,
        location_label=body.location_label,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("message", {"conversation_id": conv_id, **result["message"]})
    return result


@router.post("/conversations/{conv_id}/ai", response_model=ConversationDetail)
async def set_ai(conv_id: str, body: AiToggleRequest, repo=Depends(get_repo), hub=Depends(get_hub),
                 operator: OperatorOut = Depends(require_operator)):
    """Per-conversation AI on/off. Off -> the bot stays silent; a human replies."""
    data = repo.set_ai(conv_id, body.enabled, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("conversation_update",
                      {"id": conv_id, "ai_enabled": data["ai_enabled"], "state": data["state"]})
    return data


@router.post("/conversations/{conv_id}/handback", response_model=ConversationDetail)
async def handback(conv_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                   operator: OperatorOut = Depends(require_operator)):
    """Seamless hand-back to the AI: reopen the thread and resume autopilot."""
    data = repo.handback(conv_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("conversation_update",
                      {"id": conv_id, "ai_enabled": True, "state": "open", "assigned_to": None})
    return data


@router.post("/conversations/{conv_id}/stage", response_model=ConversationDetail)
async def set_stage(conv_id: str, body: StageRequest, repo=Depends(get_repo), hub=Depends(get_hub),
                    operator: OperatorOut = Depends(require_operator),
                    automations=Depends(get_automation_engine)):
    """Move a lead along the CRM pipeline (new_lead -> contacted -> … -> closed)."""
    if body.stage not in STAGES:
        raise HTTPException(status_code=400, detail=f"stage must be one of {STAGES}")
    data = repo.set_stage(conv_id, body.stage, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("conversation_update", {"id": conv_id, "stage": body.stage})
    # Fire any "stage_changed" Smart Triggers (e.g. auto-enrol when a lead is contacted).
    automations.dispatch(operator.org_id, "stage_changed",
                         {"conv_id": conv_id, "contact_id": data.get("contact_id"),
                          "stage": body.stage})
    return data


@router.post("/conversations/{conv_id}/assign", response_model=ConversationDetail)
async def assign_member(conv_id: str, body: AssignMemberRequest, repo=Depends(get_repo),
                        hub=Depends(get_hub), operator: OperatorOut = Depends(require_operator)):
    """Assign the lead to a team member (or clear with member=null)."""
    data = repo.assign_member(conv_id, body.member, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("conversation_update", {"id": conv_id, "assigned_to": body.member})
    return data


@router.post("/conversations/{conv_id}/typing", status_code=204)
async def typing(conv_id: str, body: TypingRequest, repo=Depends(get_repo), hub=Depends(get_hub),
                 operator: OperatorOut = Depends(require_operator)) -> None:
    """Broadcast operator typing/presence over the existing WebSocket hub."""
    if repo.get_conversation(conv_id, org_id=operator.org_id) is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    await hub.publish("typing", {"conversation_id": conv_id, "operator": operator.username,
                                 "state": body.state})
