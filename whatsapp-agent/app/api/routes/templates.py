"""Templates: approval status, quality, block rate (org-scoped).

Phase: 4/5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repo, require_admin, require_operator
from app.api.schemas import CreateTemplateRequest, OperatorOut, TemplateDetail, TemplateOut

router = APIRouter(tags=["templates"])


@router.get("/templates", response_model=list[TemplateOut])
def list_templates(vertical: str | None = None, status: str | None = None, repo=Depends(get_repo),
                   operator: OperatorOut = Depends(require_operator)):
    return repo.list_templates(org_id=operator.org_id, vertical=vertical, status=status)


@router.post("/templates", response_model=TemplateDetail, status_code=201)
def create_template(body: CreateTemplateRequest, repo=Depends(get_repo),
                    operator: OperatorOut = Depends(require_admin)):
    """Submit a template for approval (enters PENDING until Meta approves it)."""
    return repo.create_template(body.model_dump(), org_id=operator.org_id)


@router.get("/templates/{template_id}", response_model=TemplateDetail)
def get_template(template_id: str, repo=Depends(get_repo),
                 operator: OperatorOut = Depends(require_operator)):
    data = repo.get_template(template_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="template not found")
    return data
