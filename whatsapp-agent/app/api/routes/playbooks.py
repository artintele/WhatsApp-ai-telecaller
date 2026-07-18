"""Playbooks: event-anchored, multi-party follow-up automations (org-scoped).

Reads are operator-auth; create/simulate are admin-only (server also enforces).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repo, require_admin, require_operator
from app.api.schemas import (
    CreatePlaybookRequest,
    DraftPlaybookRequest,
    OperatorOut,
    PlaybookDetail,
    PlaybookDraftOut,
    PlaybookOut,
    PlaybookRunOut,
    PlaybookVocab,
    SimulatePlaybookRequest,
)
from app.core.config import get_settings
from app.playbooks.engine import EVENT_KEYS, ROLE_KEYS

router = APIRouter(tags=["playbooks"])


@router.post("/playbooks/draft", response_model=PlaybookDraftOut)
async def draft_playbook_route(body: DraftPlaybookRequest, repo=Depends(get_repo),
                               operator: OperatorOut = Depends(require_admin)):
    """Draft a playbook from a plain-English brief (configured LLM, or a MOCK draft
    when no key). Content is auto-attached from the library by tag. Not persisted —
    the operator reviews and edits before saving."""
    from app.playbooks.draft import draft_playbook, resolve_content_tags

    assets = repo.list_content(org_id=operator.org_id)
    tags = sorted({t for a in assets for t in (a.get("tags") or [])})
    draft = await draft_playbook(body.brief, event=body.event, content_tags=tags,
                                 settings=get_settings())
    resolve_content_tags(draft, lambda **kw: repo.list_content(org_id=operator.org_id, **kw))
    return draft


@router.get("/playbooks/vocab", response_model=PlaybookVocab)
def playbook_vocab(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.playbook_vocab()


@router.get("/playbooks", response_model=list[PlaybookOut])
def list_playbooks(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_playbooks(org_id=operator.org_id)


@router.post("/playbooks", response_model=PlaybookOut, status_code=201)
def create_playbook(body: CreatePlaybookRequest, repo=Depends(get_repo),
                    operator: OperatorOut = Depends(require_admin)):
    if body.trigger_event not in EVENT_KEYS:
        raise HTTPException(status_code=422, detail=f"unknown trigger_event: {body.trigger_event}")
    for track in body.tracks:
        if track.role not in ROLE_KEYS:
            raise HTTPException(status_code=422, detail=f"unknown role: {track.role}")
    return repo.create_playbook(body.model_dump(), org_id=operator.org_id)


@router.get("/playbooks/{pb_id}", response_model=PlaybookDetail)
def get_playbook(pb_id: str, repo=Depends(get_repo),
                 operator: OperatorOut = Depends(require_operator)):
    data = repo.get_playbook(pb_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="playbook not found")
    return data


@router.post("/playbooks/{pb_id}/simulate", response_model=PlaybookRunOut)
def simulate_playbook(pb_id: str, body: SimulatePlaybookRequest, repo=Depends(get_repo),
                      operator: OperatorOut = Depends(require_admin)):
    """Instantiate the playbook with the given parties + anchor and persist a run —
    the same path a real event (e.g. a booking) drives."""
    data = repo.run_playbook(operator.org_id, playbook_id=pb_id,
                             parties=[p.model_dump() for p in body.parties],
                             anchor_at=body.anchor_at)
    if data is None:
        raise HTTPException(status_code=404, detail="playbook not found")
    return data


@router.get("/playbook-runs", response_model=list[PlaybookRunOut])
def list_runs(playbook_id: str | None = None, repo=Depends(get_repo),
              operator: OperatorOut = Depends(require_operator)):
    return repo.list_playbook_runs(org_id=operator.org_id, playbook_id=playbook_id)
