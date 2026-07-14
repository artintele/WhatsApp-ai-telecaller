"""Team management — invite reps, set role/availability/hours/skills/capacity.

Org is taken from the authenticated session. Reads are open to any operator; every
mutation requires an admin (owner/admin). Passwords are stored hashed and never
returned. Members created here are both console accounts (login + RBAC role) and
sales reps that lead rotation routes to.

Phase: 6.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_team_store, require_admin, require_operator
from app.api.schemas import (
    InviteMemberRequest,
    OperatorOut,
    TeamMemberAccountOut,
    UpdateMemberRequest,
)
from app.core.security import hash_password
from app.team import ROLES, Member

router = APIRouter(tags=["team"])

# Roles an admin may grant. The single `owner` account is seeded, not invited,
# so it can never be locked out or duplicated through the API.
ASSIGNABLE_ROLES = ("admin", "agent")


def _out(m: Member) -> dict:
    return {
        "id": m.id, "username": m.username, "name": m.name, "role": m.role,
        "email": m.email, "vertical": m.vertical, "skills": m.skills,
        "working_hours": m.working_hours, "timezone": m.timezone, "weight": m.weight,
        "max_open_leads": m.max_open_leads, "is_available": m.is_available,
        "is_active": m.is_active,
    }


@router.get("/team/members", response_model=list[TeamMemberAccountOut])
def list_members(operator: OperatorOut = Depends(require_operator), store=Depends(get_team_store)):
    return [_out(m) for m in store.list(operator.org_id)]


@router.post("/team/members", response_model=TeamMemberAccountOut, status_code=201)
def invite_member(body: InviteMemberRequest, operator: OperatorOut = Depends(require_admin),
                  store=Depends(get_team_store)):
    if body.role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"role must be one of {ASSIGNABLE_ROLES}")
    try:
        member = store.add(Member(
            id="", org_id=operator.org_id, username=body.username, role=body.role,
            name=body.name, password_hash=hash_password(body.password), email=body.email,
            vertical=body.vertical, skills=body.skills, working_hours=body.working_hours,
            timezone=body.timezone, weight=body.weight, max_open_leads=body.max_open_leads,
        ))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _out(member)


@router.patch("/team/members/{member_id}", response_model=TeamMemberAccountOut)
def update_member(member_id: str, body: UpdateMemberRequest,
                  operator: OperatorOut = Depends(require_admin), store=Depends(get_team_store)):
    current = store.get(member_id)
    if current is None or current.org_id != operator.org_id:
        raise HTTPException(status_code=404, detail="member not found")
    if current.role == "owner":
        raise HTTPException(status_code=403, detail="the owner account cannot be modified via the API")
    if body.role is not None and body.role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"role must be one of {ASSIGNABLE_ROLES}")
    return _out(store.update(member_id, **body.model_dump(exclude_none=True)))


@router.delete("/team/members/{member_id}", status_code=204)
def delete_member(member_id: str, operator: OperatorOut = Depends(require_admin),
                  store=Depends(get_team_store)) -> None:
    current = store.get(member_id)
    if current is None or current.org_id != operator.org_id:
        raise HTTPException(status_code=404, detail="member not found")
    if current.role == "owner":
        raise HTTPException(status_code=403, detail="the owner account cannot be deleted")
    store.delete(member_id)


# Expose the role list for clients/UI building (no auth-sensitive data).
@router.get("/team/roles")
def list_roles(_: OperatorOut = Depends(require_operator)) -> dict:
    return {"roles": list(ROLES), "assignable": list(ASSIGNABLE_ROLES)}
