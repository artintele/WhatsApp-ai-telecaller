"""Operator console: team roster + lead assignment / reassignment.

Org is taken from the authenticated session.

Phase: 5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_rotator, require_admin, require_operator
from app.api.schemas import AssignmentOut, AssignRequest, OperatorOut, ReassignRequest, TeamMemberOut
from app.sales.rotation import set_org_strategy

router = APIRouter(tags=["rotation"])


def _assignment_out(repo, a) -> dict:
    member = repo.member(a.member_id) if a.member_id else None
    return {
        "id": a.id, "lead_key": a.lead_key, "contact_id": a.contact_id, "member_id": a.member_id,
        "member_name": getattr(member, "name", None) if member else None,
        "strategy": a.strategy, "status": a.status, "reason": a.reason, "assigned_at": a.assigned_at,
    }


@router.get("/team", response_model=list[TeamMemberOut])
def list_team(operator: OperatorOut = Depends(require_operator), rotator=Depends(get_rotator)):
    _, repo = rotator
    return [
        {"id": str(m.id), "name": m.name, "vertical": m.vertical, "skills": m.skills,
         "weight": m.weight, "is_available": m.is_available, "is_active": m.is_active}
        for m in repo.team(operator.org_id)
    ]


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(operator: OperatorOut = Depends(require_operator), rotator=Depends(get_rotator)):
    _, repo = rotator
    return [_assignment_out(repo, a) for a in repo.assignments(operator.org_id)]


@router.post("/leads/{contact_id}/assign", response_model=AssignmentOut)
def assign_lead(contact_id: str, body: AssignRequest,
                operator: OperatorOut = Depends(require_admin), rotator=Depends(get_rotator)):
    rotor, repo = rotator
    if body.strategy:
        set_org_strategy(operator.org_id, body.strategy)
    assignment = rotor.assign(operator.org_id, lead_key=contact_id, contact_id=contact_id,
                              vertical=body.vertical, source="manual")
    return _assignment_out(repo, assignment)


@router.post("/assignments/{assignment_id}/reassign", response_model=AssignmentOut)
def reassign(assignment_id: str, body: ReassignRequest,
             _: OperatorOut = Depends(require_admin), rotator=Depends(get_rotator)):
    rotor, repo = rotator
    result = rotor.reassign(assignment_id, to_member_id=body.member_id, reason=body.reason)
    if result is None:
        raise HTTPException(status_code=404, detail="assignment not found")
    return _assignment_out(repo, result)
