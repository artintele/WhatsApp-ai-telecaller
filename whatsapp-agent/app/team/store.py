"""In-memory team / operator-account store (MOCK double).

Every external dependency sits behind a Protocol with a MOCK double; production
swaps a ``DbTeamStore`` with the same surface (the ``team_members`` table grows
``username`` / ``password_hash`` / ``role`` / ``timezone`` / ``max_open_leads``).

No secret is ever stored in the clear: passwords are PBKDF2 hashes, and ``Member``
is never serialized directly to the API (see ``schemas.TeamMemberAccountOut``).

Phase: 6.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from typing import Protocol, runtime_checkable

from app.core.security import hash_password

# RBAC roles, ordered most→least privileged. ``owner`` is the org superuser.
ROLES = ("owner", "admin", "agent")


@dataclass(slots=True)
class Member:
    id: str
    org_id: str
    username: str
    role: str
    name: str
    password_hash: str = ""        # "" -> account cannot log in (rotation-only rep)
    email: str | None = None
    vertical: str | None = None
    skills: list[str] = field(default_factory=list)
    # {"start_hour": 9, "end_hour": 18, "days": [0,1,2,3,4]} (Mon=0); {} = always on.
    working_hours: dict = field(default_factory=dict)
    timezone: str | None = None    # IANA tz, e.g. "Asia/Kolkata"; None -> UTC
    weight: int = 1
    max_open_leads: int = 0        # 0 -> unlimited; >0 -> rotation capacity cap
    is_available: bool = True
    is_active: bool = True

    @property
    def routable(self) -> bool:
        """A rep that lead rotation may assign to (agents/admins, not the owner)."""
        return self.is_active and self.role in ("admin", "agent")


@runtime_checkable
class TeamStore(Protocol):
    def list(self, org_id: str) -> list[Member]: ...
    def get(self, member_id: str) -> Member | None: ...
    def get_by_username(self, username: str) -> Member | None: ...
    def add(self, member: Member) -> Member: ...
    def update(self, member_id: str, **fields) -> Member | None: ...
    def delete(self, member_id: str) -> bool: ...


class InMemoryTeamStore:
    """Process-wide MOCK store keyed by member id, with a username index."""

    def __init__(self) -> None:
        self._members: dict[str, Member] = {}

    def list(self, org_id: str) -> list[Member]:
        return [m for m in self._members.values() if m.org_id == org_id]

    def get(self, member_id: str) -> Member | None:
        return self._members.get(str(member_id))

    def get_by_username(self, username: str) -> Member | None:
        return next((m for m in self._members.values() if m.username == username), None)

    def add(self, member: Member) -> Member:
        if not member.id:
            member = replace(member, id=str(uuid.uuid4()))
        if self.get_by_username(member.username):
            raise ValueError(f"username already exists: {member.username!r}")
        self._members[member.id] = member
        return member

    def update(self, member_id: str, **fields) -> Member | None:
        current = self.get(member_id)
        if current is None:
            return None
        updated = replace(current, **{k: v for k, v in fields.items() if v is not None})
        self._members[updated.id] = updated
        return updated

    def delete(self, member_id: str) -> bool:
        return self._members.pop(str(member_id), None) is not None


def seed_team_store(store: TeamStore, *, owner_username: str, owner_password: str,
                    org_id: str) -> None:
    """Seed the org owner (from env credentials) plus a demo agent roster.

    The owner is the only seeded account that can log in by default; demo reps are
    rotation-only (no password) until an admin invites them with credentials.
    """
    store.add(Member(
        id="tm-owner", org_id=org_id, username=owner_username, role="owner",
        name="Owner", password_hash=hash_password(owner_password) if owner_password else "",
    ))
    demo_reps = [
        ("tm-1", "asha", "Asha", "education", "Asia/Kolkata"),
        ("tm-2", "ravi", "Ravi", "bfsi", "Asia/Kolkata"),
        ("tm-3", "meena", "Meena", None, "Asia/Kolkata"),
    ]
    for mid, username, name, vertical, tz in demo_reps:
        store.add(Member(
            id=mid, org_id=org_id, username=username, role="agent", name=name,
            vertical=vertical, timezone=tz, working_hours={},
        ))
