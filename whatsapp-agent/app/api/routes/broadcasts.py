"""Broadcasts + create/pause mutations (org-scoped).

Phase: 4/5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_hub, get_repo, require_admin, require_operator
from app.api.schemas import BroadcastDetail, BroadcastOut, CreateBroadcastRequest, OperatorOut

router = APIRouter(tags=["broadcasts"])


@router.get("/broadcasts", response_model=list[BroadcastOut])
def list_broadcasts(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_broadcasts(org_id=operator.org_id)


@router.post("/broadcasts", response_model=BroadcastOut, status_code=201)
async def create_broadcast(body: CreateBroadcastRequest, repo=Depends(get_repo), hub=Depends(get_hub),
                           operator: OperatorOut = Depends(require_admin)):
    data = repo.create_broadcast(body.model_dump(), org_id=operator.org_id)
    await hub.publish("broadcast_update", {"id": data["id"], "status": data["status"]})
    return data


@router.get("/broadcasts/{broadcast_id}", response_model=BroadcastDetail)
def get_broadcast(broadcast_id: str, repo=Depends(get_repo),
                  operator: OperatorOut = Depends(require_operator)):
    data = repo.get_broadcast(broadcast_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="broadcast not found")
    return data


@router.post("/broadcasts/{broadcast_id}/pause", response_model=BroadcastOut)
async def pause_broadcast(broadcast_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                          operator: OperatorOut = Depends(require_admin)):
    data = repo.pause_broadcast(broadcast_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="broadcast not found")
    await hub.publish("broadcast_update", {"id": broadcast_id, "status": "paused"})
    return data
