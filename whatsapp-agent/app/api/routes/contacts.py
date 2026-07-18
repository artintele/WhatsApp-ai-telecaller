"""Contacts + consent status + audience categories.

Phase: 4 (+ audience foundation).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repo, require_admin, require_operator
from app.api.schemas import (
    AudienceCategoryOut,
    ContactDetail,
    ContactSummary,
    OperatorOut,
    UpdateContactRequest,
)
from app.services.audience import is_valid_category

router = APIRouter(tags=["contacts"])


@router.get("/audience/categories", response_model=list[AudienceCategoryOut])
def list_audience_categories(repo=Depends(get_repo),
                             operator: OperatorOut = Depends(require_operator)):
    """The patient-lifecycle category vocabulary with live per-category counts."""
    return repo.audience_categories(org_id=operator.org_id)


@router.get("/contacts", response_model=list[ContactSummary])
def list_contacts(vertical: str | None = None, category: str | None = None,
                  q: str | None = None, limit: int = 50,
                  repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_contacts(org_id=operator.org_id, vertical=vertical,
                              category=category, q=q, limit=limit)


@router.get("/contacts/{contact_id}", response_model=ContactDetail)
def get_contact(contact_id: str, repo=Depends(get_repo),
                operator: OperatorOut = Depends(require_operator)):
    data = repo.get_contact(contact_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="contact not found")
    return data


@router.patch("/contacts/{contact_id}", response_model=ContactSummary)
def update_contact(contact_id: str, body: UpdateContactRequest, repo=Depends(get_repo),
                   operator: OperatorOut = Depends(require_admin)):
    """Set a contact's audience category and/or tags."""
    if body.category is not None and body.category != "" and not is_valid_category(body.category):
        raise HTTPException(status_code=422, detail=f"unknown category: {body.category}")
    kwargs: dict = {}
    if body.category is not None:
        kwargs["category"] = body.category
    if body.tags is not None:
        kwargs["tags"] = body.tags
    if not kwargs:
        raise HTTPException(status_code=422, detail="nothing to update")
    data = repo.update_contact(contact_id, org_id=operator.org_id, **kwargs)
    if data is None:
        raise HTTPException(status_code=404, detail="contact not found")
    return data
