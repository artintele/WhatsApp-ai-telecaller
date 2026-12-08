"""Contacts + consent status.

Phase: 4.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repo, require_operator
from app.api.schemas import ContactDetail, ContactSummary, OperatorOut

router = APIRouter(tags=["contacts"])


@router.get("/contacts", response_model=list[ContactSummary])
def list_contacts(vertical: str | None = None, q: str | None = None, limit: int = 50,
                  repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_contacts(org_id=operator.org_id, vertical=vertical, q=q, limit=limit)


@router.get("/contacts/{contact_id}", response_model=ContactDetail)
def get_contact(contact_id: str, repo=Depends(get_repo),
                operator: OperatorOut = Depends(require_operator)):
    data = repo.get_contact(contact_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="contact not found")
    return data
