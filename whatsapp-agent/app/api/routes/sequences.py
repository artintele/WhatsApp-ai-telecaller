"""Sequences, enrollments, and stop-enrollment mutation (org-scoped).

Phase: 4/5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_repo, require_admin, require_operator
from app.api.schemas import (
    CreateSequenceRequest,
    EnrollCategoryResult,
    EnrollmentOut,
    OperatorOut,
    SequenceDetail,
    SequenceOut,
)
from app.services.audience import is_valid_category

router = APIRouter(tags=["sequences"])


@router.get("/sequences", response_model=list[SequenceOut])
def list_sequences(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_sequences(org_id=operator.org_id)


@router.post("/sequences", response_model=SequenceOut, status_code=201)
def create_sequence(body: CreateSequenceRequest, repo=Depends(get_repo),
                    operator: OperatorOut = Depends(require_admin)):
    return repo.create_sequence(body.model_dump(), org_id=operator.org_id)


@router.get("/sequences/{seq_id}", response_model=SequenceDetail)
def get_sequence(seq_id: str, repo=Depends(get_repo),
                 operator: OperatorOut = Depends(require_operator)):
    data = repo.get_sequence(seq_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="sequence not found")
    return data


@router.get("/sequences/{seq_id}/enrollments", response_model=list[EnrollmentOut])
def list_enrollments(seq_id: str, state: str | None = None, repo=Depends(get_repo),
                     operator: OperatorOut = Depends(require_operator)):
    return repo.list_enrollments(seq_id, org_id=operator.org_id, state=state)


@router.post("/sequences/{seq_id}/enroll-category", response_model=EnrollCategoryResult)
def enroll_category(seq_id: str, category: str, repo=Depends(get_repo),
                    operator: OperatorOut = Depends(require_admin)):
    """Enroll every contactable contact in a category into this sequence."""
    if not is_valid_category(category):
        raise HTTPException(status_code=422, detail=f"unknown category: {category}")
    data = repo.enroll_category(operator.org_id, seq_id, category)
    if data is None:
        raise HTTPException(status_code=404, detail="sequence not found")
    return data


@router.post("/enrollments/{enrollment_id}/stop", response_model=EnrollmentOut)
def stop_enrollment(enrollment_id: str, repo=Depends(get_repo),
                    operator: OperatorOut = Depends(require_admin)):
    data = repo.stop_enrollment(enrollment_id, org_id=operator.org_id)
    if data is None:
        raise HTTPException(status_code=404, detail="enrollment not found")
    return data
