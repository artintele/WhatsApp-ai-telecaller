"""Stage 0B: lead.created fans out to rotation (+ enroll hook)."""

from __future__ import annotations

from types import SimpleNamespace

from app.sales.events import CompositeEventSink, InMemoryEventSink, LeadCreatedHandler
from app.sales.rotation import InMemoryRotationRepository, Rotator


def _rotator(org):
    repo = InMemoryRotationRepository()
    repo.add_member(SimpleNamespace(id="m1", org_id=org, name="A", vertical=None, skills=[],
                                    weight=1, working_hours={}, is_available=True, is_active=True))
    return Rotator(repo=repo), repo


def test_lead_created_records_assigns_and_enrolls():
    rotor, repo = _rotator("orgX")
    recorder = InMemoryEventSink()
    enrolled: list[str] = []
    sink = CompositeEventSink(recorder, LeadCreatedHandler(rotor, enroller=lambda p: enrolled.append(p["contact_id"])))

    sink.emit("lead.created", {"org_id": "orgX", "contact_id": "c1", "leadgen_id": "L1"})

    assert recorder.events[0]["type"] == "lead.created"          # recorded
    assignments = repo.assignments("orgX")
    assert len(assignments) == 1 and assignments[0].member_id == "m1"  # auto-assigned
    assert assignments[0].lead_key == "L1"
    assert enrolled == ["c1"]                                    # enroll hook fired


def test_handler_ignores_other_events():
    rotor, repo = _rotator("orgY")
    LeadCreatedHandler(rotor).emit("something.else", {"org_id": "orgY"})
    assert repo.assignments("orgY") == []
