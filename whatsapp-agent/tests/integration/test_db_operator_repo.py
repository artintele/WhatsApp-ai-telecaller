"""DbOperatorRepository + production stores against a real migrated Postgres.

The restart-survival story in test form: everything written through the
production data layer must be readable through a FRESH repository instance
(same as a process restart, minus the process).
"""

from __future__ import annotations

import uuid

import pytest

from app.api.db_repo import DbOperatorRepository
from app.api.prod_stores import DbAutomationStore, DbBusinessProfiles, DbTeamStore
from app.automation.engine import Automation
from app.team.store import Member

ORG = f"it-org-{uuid.uuid4().hex[:8]}"  # isolated tenant per test run


@pytest.fixture()
def repo(db):
    return DbOperatorRepository()


def test_lead_survives_a_new_repo_instance(repo):
    detail = repo.create_lead(name="IT Lead", phone="+919000000001", org_id=ORG)
    assert detail["stage"] == "new_lead"
    fresh = DbOperatorRepository()  # a "restart"
    got = fresh.get_conversation(detail["id"], org_id=ORG)
    assert got is not None
    assert got["contact"]["contact_label"].startswith("IT Lead")


def test_resolve_dedupes_by_phone(repo):
    first = repo.resolve_contact_conversation(ORG, "+91 90000-00002", name="Dedupe")
    again = repo.resolve_contact_conversation(ORG, "919000000002")
    assert first["created"] is True
    assert again["created"] is False
    assert again["contact_id"] == first["contact_id"]


def test_stage_and_timeline_roundtrip(repo):
    detail = repo.create_lead(name="Stage", phone="+919000000003", org_id=ORG)
    repo.set_stage(detail["id"], "contacted", org_id=ORG)
    repo.record_channel_message(detail["id"], channel="voice", direction="inbound",
                                body="Call completed · appointment_booked", org_id=ORG)
    got = DbOperatorRepository().get_conversation(detail["id"], org_id=ORG)
    assert got["stage"] == "contacted"
    assert any(m.get("channel") == "voice" for m in got["messages"])


def test_sequence_enroll_and_anchor(repo):
    repo.create_sequence({"key": f"it-seq-{ORG}", "name": "IT seq",
                          "steps": [{"offset_hours": 0, "text": "hi"},
                                    {"offset_hours": -24, "anchor": "appointment",
                                     "text": "reminder"}]}, org_id=ORG)
    detail = repo.create_lead(name="Enrollee", phone="+919000000004", org_id=ORG)
    enr = repo.enroll_contact(ORG, detail["contact_id"], f"it-seq-{ORG}",
                              anchor_at="2030-01-02T10:00:00+05:30")
    assert enr is not None and enr["state"] == "active"
    assert len(enr["schedule"]) == 2  # anchored reminder computed and persisted


def test_automation_store_roundtrip(db):
    store = DbAutomationStore()
    rule = store.add(Automation(id="", org_id=ORG, name="IT rule", when="call_completed",
                                then="start_sequence", params={"sequence_key": "x"},
                                match={"disposition": "appointment_booked"}))
    fresh = DbAutomationStore().get(rule.id)
    assert fresh is not None and fresh.match == {"disposition": "appointment_booked"}
    assert DbAutomationStore().toggle(rule.id, False).enabled is False
    assert DbAutomationStore().delete(rule.id) is True


def test_profile_and_team_roundtrip(db):
    profiles = DbBusinessProfiles()
    profiles[ORG] = {"name": "IT Clinic", "role_mode": "receptionist",
                     "qualification_questions": ["Which doctor?"]}
    again = DbBusinessProfiles()[ORG]
    assert again["name"] == "IT Clinic"
    assert again["role_mode"] == "receptionist"  # JSONB passthrough field

    team = DbTeamStore()
    m = team.add(Member(id="", org_id=ORG, username=f"it-{ORG}", role="agent",
                        name="IT Agent", password_hash="x"))
    assert DbTeamStore().get_by_username(f"it-{ORG}").name == "IT Agent"
    assert DbTeamStore().delete(m.id) is True
