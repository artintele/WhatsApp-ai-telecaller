"""Tests for automatic lead rotation: fairness, availability fallback, audit, idempotency."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.sales.rotation import (
    InMemoryRotationRepository,
    Rotator,
    RotationEventHandler,
    set_org_strategy,
)

# Weekday 10:00 (inside typical working hours).
T_OPEN = datetime(2026, 6, 24, 10, 0, tzinfo=timezone.utc)  # Wednesday
T_WEEKEND = datetime(2026, 6, 27, 10, 0, tzinfo=timezone.utc)  # Saturday


def _member(mid, org, **kw):
    base = dict(id=mid, org_id=org, name=mid, vertical=None, skills=[], weight=1,
                working_hours={}, is_available=True, is_active=True)
    base.update(kw)
    return SimpleNamespace(**base)


def _rotator(*members):
    repo = InMemoryRotationRepository()
    for m in members:
        repo.add_member(m)
    return Rotator(repo=repo), repo


# --- round-robin fairness ---------------------------------------------------

def test_round_robin_distributes_fairly():
    rotor, repo = _rotator(_member("a", "rr"), _member("b", "rr"), _member("c", "rr"))
    for i in range(9):
        rotor.assign("rr", lead_key=f"L{i}", now=T_OPEN)
    counts = {m: repo.active_count(m) for m in ("a", "b", "c")}
    assert counts == {"a": 3, "b": 3, "c": 3}


# --- availability ------------------------------------------------------------

def test_unavailable_reps_are_skipped():
    rotor, repo = _rotator(_member("a", "av"), _member("b", "av", is_available=False))
    for i in range(4):
        rotor.assign("av", lead_key=f"L{i}", now=T_OPEN)
    assert repo.active_count("a") == 4 and repo.active_count("b") == 0


def test_inactive_reps_are_skipped():
    rotor, repo = _rotator(_member("a", "ac"), _member("b", "ac", is_active=False))
    rotor.assign("ac", lead_key="L1", now=T_OPEN)
    assert repo.active_count("a") == 1 and repo.active_count("b") == 0


def test_outside_working_hours_falls_back_to_queue():
    rotor, repo = _rotator(_member("a", "hrs", working_hours={"start_hour": 9, "end_hour": 18, "days": [0, 1, 2, 3, 4]}))
    a = rotor.assign("hrs", lead_key="L1", now=T_WEEKEND)  # Saturday -> not working
    assert a.status == "queued" and a.member_id is None and a.reason == "no_available_rep"


def test_no_available_rep_uses_fallback_queue():
    rotor, repo = _rotator(_member("a", "fb", is_available=False))
    a = rotor.assign("fb", lead_key="L1", now=T_OPEN)
    assert a.status == "queued" and a.member_id is None and a.reason == "no_available_rep"


# --- audit + idempotency -----------------------------------------------------

def test_assignment_is_audited_with_who_when_why():
    rotor, repo = _rotator(_member("a", "ad"))
    a = rotor.assign("ad", lead_key="L1", contact_id="c1", now=T_OPEN)
    assert a.member_id == "a"          # who
    assert a.assigned_at == T_OPEN     # when
    assert a.reason == "auto:round_robin"  # why
    assert a.contact_id == "c1"


def test_assign_is_idempotent_per_lead():
    rotor, repo = _rotator(_member("a", "id"), _member("b", "id"))
    first = rotor.assign("id", lead_key="L1", now=T_OPEN)
    again = rotor.assign("id", lead_key="L1", now=T_OPEN)
    assert first.id == again.id
    assert len(repo.assignments("id")) == 1


# --- weighted + skill --------------------------------------------------------

def test_weighted_strategy_favours_higher_weight():
    set_org_strategy("wt", "weighted")
    rotor, repo = _rotator(_member("light", "wt", weight=1), _member("heavy", "wt", weight=3))
    for i in range(8):
        rotor.assign("wt", lead_key=f"L{i}", now=T_OPEN)
    assert repo.active_count("heavy") > repo.active_count("light")


def test_skill_strategy_matches_vertical():
    set_org_strategy("sk", "skill")
    rotor, repo = _rotator(_member("edu", "sk", vertical="education"), _member("fin", "sk", vertical="bfsi"))
    rotor.assign("sk", lead_key="L1", vertical="education", now=T_OPEN)
    assert repo.active_count("edu") == 1 and repo.active_count("fin") == 0


# --- reassignment + event handler -------------------------------------------

def test_reassign_logs_new_record_with_reason():
    rotor, repo = _rotator(_member("a", "re"), _member("b", "re"))
    first = rotor.assign("re", lead_key="L1", now=T_OPEN)
    moved = rotor.reassign(first.id, to_member_id="b", reason="customer request", now=T_OPEN)
    assert moved.status == "reassigned" and moved.member_id == "b"
    assert moved.reason == "manual:customer request"
    assert len(repo.assignments("re")) == 2  # append-only audit trail


def test_lead_created_event_triggers_assignment():
    rotor, repo = _rotator(_member("a", "ev"))
    handler = RotationEventHandler(rotor)
    handler.emit("lead.created", {"org_id": "ev", "contact_id": "c1", "leadgen_id": "LEAD-1"})
    assignments = repo.assignments("ev")
    assert len(assignments) == 1 and assignments[0].member_id == "a"
    assert assignments[0].lead_key == "LEAD-1"
