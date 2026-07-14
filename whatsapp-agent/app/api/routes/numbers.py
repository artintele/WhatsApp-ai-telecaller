"""Numbers: quality, tier, warm-up state, circuit-breaker + pause/resume (org-scoped).

Phase: 4/5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_hub, get_repo, require_admin, require_operator
from app.api.schemas import NumberDetail, NumberOut, OperatorOut

router = APIRouter(tags=["numbers"])


@router.get("/numbers", response_model=list[NumberOut])
def list_numbers(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_numbers(org_id=operator.org_id)


@router.get("/numbers/{number_id}", response_model=NumberDetail)
def get_number(number_id: str, repo=Depends(get_repo),
               operator: OperatorOut = Depends(require_operator)):
    data = repo.get_number(number_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="number not found")
    return data


@router.post("/numbers/{number_id}/pause", response_model=NumberOut)
async def pause_number(number_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                       operator: OperatorOut = Depends(require_admin)):
    data = repo.pause_number(number_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="number not found")
    await hub.publish("number_update", {"id": number_id, "status": "paused"})
    return data


@router.post("/numbers/{number_id}/resume", response_model=NumberOut)
async def resume_number(number_id: str, repo=Depends(get_repo), hub=Depends(get_hub),
                        operator: OperatorOut = Depends(require_admin)):
    data = repo.resume_number(number_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="number not found")
    await hub.publish("number_update", {"id": number_id, "status": data["status"]})
    return data
