"""Automatic lead rotation.

On a ``lead.created`` event, assign the lead to a rep using a per-org strategy —
``round_robin`` (least-loaded for fairness), ``weighted`` (least loaded per weight),
or ``skill`` (filter to matching vertical/skills, then least-loaded) — skipping reps
that are inactive, toggled unavailable, or outside working hours. When no one is
eligible, the lead goes to a fallback queue (no rep, status ``queued``).

Every action is idempotent (one assignment per ``lead_key``) and auditable: each
assign/reassign/queue is an append-only record with who/when/why.

Phase: 5.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.utils.time_windows import utcnow

STRATEGIES = ("round_robin", "weighted", "skill")
_ACTIVE_STATUSES = {"assigned", "reassigned", "queued"}

# Per-org strategy registry (configurable).
_ORG_STRATEGY: dict[str, str] = {}


def set_org_strategy(org_id: str, strategy: str) -> None:
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy: {strategy!r}")
    _ORG_STRATEGY[org_id] = strategy


def strategy_for(org_id: str) -> str:
    return _ORG_STRATEGY.get(org_id, "round_robin")


@dataclass(slots=True)
class Assignment:
    id: str
    org_id: str
    lead_key: str
    contact_id: str | None
    member_id: str | None
    strategy: str
    status: str
    reason: str
    assigned_at: datetime


@runtime_checkable
class RotationRepository(Protocol):
    def team(self, org_id: str) -> list[Any]: ...
    def member(self, member_id: str) -> Any | None: ...
    def latest_assignment(self, org_id: str, lead_key: str) -> Assignment | None: ...
    def active_count(self, member_id: str) -> int: ...
    def record(self, assignment: Assignment) -> Assignment: ...
    def get(self, assignment_id: str) -> Assignment | None: ...
    def assignments(self, org_id: str) -> list[Assignment]: ...


class InMemoryRotationRepository:
    def __init__(self) -> None:
        self._members: dict[str, Any] = {}
        self._assignments: list[Assignment] = []

    def add_member(self, member: Any) -> None:
        self._members[str(member.id)] = member

    def team(self, org_id: str) -> list[Any]:
        return [m for m in self._members.values() if getattr(m, "org_id", None) == org_id]

    def member(self, member_id: str) -> Any | None:
        return self._members.get(str(member_id)) if member_id else None

    def latest_assignment(self, org_id: str, lead_key: str) -> Assignment | None:
        rows = [a for a in self._assignments if a.org_id == org_id and a.lead_key == lead_key]
        return rows[-1] if rows else None

    def active_count(self, member_id: str) -> int:
        return sum(1 for a in self._assignments
                   if a.member_id == str(member_id) and a.status in {"assigned", "reassigned"})

    def record(self, assignment: Assignment) -> Assignment:
        self._assignments.append(assignment)
        return assignment

    def get(self, assignment_id: str) -> Assignment | None:
        return next((a for a in self._assignments if a.id == assignment_id), None)

    def assignments(self, org_id: str) -> list[Assignment]:
        return [a for a in self._assignments if a.org_id == org_id]


class TeamStoreRotationRepository(InMemoryRotationRepository):
    """RotationRepository backed by the live team store: ``team`` reflects the
    routable reps (their role / capacity / working hours / timezone), while the
    assignment audit trail is kept in memory (inherited)."""

    def __init__(self, team_store) -> None:
        super().__init__()
        self._team_store = team_store

    def team(self, org_id: str) -> list[Any]:
        return [m for m in self._team_store.list(org_id) if getattr(m, "routable", True)]

    def member(self, member_id: str) -> Any | None:
        return self._team_store.get(member_id) if member_id else None


def _within_hours(working_hours: dict | None, now: datetime) -> bool:
    if not working_hours:
        return True
    days = working_hours.get("days")
    if days is not None and now.weekday() not in days:
        return False
    start, end = working_hours.get("start_hour"), working_hours.get("end_hour")
    if start is not None and end is not None and not (start <= now.hour < end):
        return False
    return True


def _local_now(member: Any, now: datetime) -> datetime:
    """A rep's working hours are evaluated in the rep's own timezone."""
    tz = getattr(member, "timezone", None)
    if not tz or now.tzinfo is None:
        return now
    try:
        return now.astimezone(ZoneInfo(tz))
    except (ZoneInfoNotFoundError, ValueError):
        return now


def _at_capacity(repo: "RotationRepository", member: Any) -> bool:
    cap = getattr(member, "max_open_leads", 0) or 0
    return cap > 0 and repo.active_count(str(member.id)) >= cap


class Rotator:
    def __init__(self, *, repo: RotationRepository) -> None:
        self._repo = repo

    def _available(self, member: Any, now: datetime) -> bool:
        return (
            bool(getattr(member, "is_active", True))
            and bool(getattr(member, "is_available", True))
            and not _at_capacity(self._repo, member)
            and _within_hours(getattr(member, "working_hours", None), _local_now(member, now))
        )

    @staticmethod
    def _skill_match(member: Any, vertical: str | None, required_skills: list[str] | None) -> bool:
        m_vertical = getattr(member, "vertical", None)
        if vertical and m_vertical and m_vertical != vertical:
            return False
        if required_skills and not (set(required_skills) & set(getattr(member, "skills", []) or [])):
            return False
        return True

    def _pick(self, eligible: list[Any], strategy: str) -> Any:
        if strategy == "weighted":
            return min(eligible, key=lambda m: self._repo.active_count(str(m.id)) / max(1, getattr(m, "weight", 1) or 1))
        # round_robin / skill -> least-loaded (stable: ties keep team order -> fair rotation).
        return min(eligible, key=lambda m: self._repo.active_count(str(m.id)))

    def _emit(self, *, org_id, lead_key, contact_id, member_id, strategy, status, reason, now) -> Assignment:
        return self._repo.record(Assignment(
            id=str(uuid.uuid4()), org_id=org_id, lead_key=lead_key, contact_id=contact_id,
            member_id=member_id, strategy=strategy, status=status, reason=reason, assigned_at=now,
        ))

    def assign(
        self,
        org_id: str,
        *,
        lead_key: str,
        contact_id: str | None = None,
        vertical: str | None = None,
        required_skills: list[str] | None = None,
        now: datetime | None = None,
        source: str = "auto",
    ) -> Assignment:
        now = now or utcnow()
        existing = self._repo.latest_assignment(org_id, lead_key)
        if existing and existing.status in _ACTIVE_STATUSES:
            return existing  # idempotent

        strategy = strategy_for(org_id)
        eligible = [m for m in self._repo.team(org_id) if self._available(m, now)]
        if strategy == "skill":
            eligible = [m for m in eligible if self._skill_match(m, vertical, required_skills)]

        if not eligible:
            return self._emit(org_id=org_id, lead_key=lead_key, contact_id=contact_id, member_id=None,
                              strategy=strategy, status="queued", reason="no_available_rep", now=now)

        chosen = self._pick(eligible, strategy)
        return self._emit(org_id=org_id, lead_key=lead_key, contact_id=contact_id, member_id=str(chosen.id),
                         strategy=strategy, status="assigned", reason=f"{source}:{strategy}", now=now)

    def reassign(
        self, assignment_id: str, *, to_member_id: str | None = None, reason: str,
        now: datetime | None = None,
    ) -> Assignment | None:
        now = now or utcnow()
        current = self._repo.get(assignment_id)
        if current is None:
            return None
        member_id = to_member_id
        if member_id is None:
            # Re-run the strategy excluding the current rep.
            eligible = [m for m in self._repo.team(current.org_id)
                        if self._available(m, now) and str(m.id) != current.member_id]
            member_id = str(self._pick(eligible, strategy_for(current.org_id)).id) if eligible else None
        status = "reassigned" if member_id else "queued"
        return self._emit(org_id=current.org_id, lead_key=current.lead_key, contact_id=current.contact_id,
                         member_id=member_id, strategy=current.strategy, status=status,
                         reason=f"manual:{reason}", now=now)


class RotationEventHandler:
    """An EventSink that auto-assigns on ``lead.created`` (wire as the lead event sink)."""

    def __init__(self, rotator: Rotator) -> None:
        self._rotator = rotator
        self.events: list[dict] = []

    def emit(self, event_type: str, payload: dict) -> None:
        self.events.append({"type": event_type, "payload": payload})
        if event_type == "lead.created":
            self._rotator.assign(
                payload["org_id"],
                lead_key=payload.get("leadgen_id") or payload.get("contact_id"),
                contact_id=payload.get("contact_id"),
                vertical=payload.get("vertical"),
                source="lead.created",
            )
