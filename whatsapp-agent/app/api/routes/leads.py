"""Pipeline leads — manual add + bulk import (org-scoped).

A lead is a contact + an open conversation at stage ``new_lead``. Import accepts
parsed rows ({name, phone}) — CSV parsing happens client-side so there's no
multipart dependency. Org comes from the session.

Phase: 6.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_automation_engine, get_repo, require_operator
from app.api.schemas import ConversationDetail, CreateLeadRequest, ImportLeadsRequest, OperatorOut

router = APIRouter(tags=["leads"])


@router.post("/leads", response_model=ConversationDetail, status_code=201)
def create_lead(body: CreateLeadRequest, repo=Depends(get_repo),
                operator: OperatorOut = Depends(require_operator),
                automations=Depends(get_automation_engine)):
    lead = repo.create_lead(name=body.name, phone=body.phone, vertical=body.vertical,
                            org_id=operator.org_id)
    # Fire any "new_lead" Smart Triggers (e.g. auto-enrol in an onboarding sequence,
    # or place a voice call). Phone is included so call-placing actions can reach out.
    automations.dispatch(operator.org_id, "new_lead",
                         {"conv_id": lead["id"], "contact_id": lead["contact_id"],
                          "phone": body.phone})
    return lead


@router.post("/leads/import")
def import_leads(body: ImportLeadsRequest, repo=Depends(get_repo),
                 operator: OperatorOut = Depends(require_operator),
                 automations=Depends(get_automation_engine)):
    result = repo.import_leads(body.rows, org_id=operator.org_id)
    # Fire new_lead for each genuinely new contact so import-driven Smart Triggers run
    # (e.g. CSV -> place_call -> nurture). Deduped rows (existing contacts) don't re-fire.
    for lead in result["leads"]:
        if lead.get("created"):
            automations.dispatch(operator.org_id, "new_lead",
                                 {"conv_id": lead["conversation_id"], "contact_id": lead["contact_id"],
                                  "phone": lead["phone"]})
    return {"created": result["created"]}
