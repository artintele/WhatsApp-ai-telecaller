"""The send dispatcher: due-work delivery + window/template compliance."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from app.api.mock_data import MockOperatorRepository
from app.bsp.providers.mock import MockBSP
from app.scheduling.dispatcher import deliver_item, run_once
from app.utils.time_windows import utcnow

ORG = "org-demo"


def _run(coro):
    return asyncio.run(coro)


def test_out_of_window_freetext_is_deferred():
    bsp = MockBSP()
    item = {"role": "patient", "wa_id": "919000000001", "text": "hi", "template_name": None}
    out = _run(deliver_item(bsp, item, window_open=False, contactable=True))
    assert out == "deferred"
    assert bsp.sent == []


def test_out_of_window_template_is_sent():
    bsp = MockBSP()
    item = {"role": "patient", "wa_id": "919000000001", "template_name": "welcome",
            "template_language": "en"}
    out = _run(deliver_item(bsp, item, window_open=False, contactable=True))
    assert out == "sent"
    assert bsp.sent and bsp.sent[0]["type"] == "template"


def test_internal_role_sends_freetext_without_window():
    bsp = MockBSP()
    item = {"role": "doctor", "wa_id": "919888888888", "text": "New booking"}
    out = _run(deliver_item(bsp, item, window_open=False, contactable=True))
    assert out == "sent"
    assert bsp.sent and bsp.sent[0]["type"] == "text"


def test_optout_external_is_suppressed():
    bsp = MockBSP()
    item = {"role": "patient", "wa_id": "919000000001", "text": "hi"}
    out = _run(deliver_item(bsp, item, window_open=True, contactable=False))
    assert out == "suppressed"
    assert bsp.sent == []


def test_run_once_delivers_due_playbook_items_and_marks_them():
    repo = MockOperatorRepository()
    bsp = MockBSP()
    # A run whose first (template) item is already due; later free-text items are future.
    run = repo.run_playbook(ORG, playbook_id="pb1", anchor_at=(utcnow() + timedelta(days=2)).isoformat(),
                            parties=[{"role": "patient", "label": "Asha", "wa_id": "919812345670"},
                                     {"role": "doctor", "label": "Dr", "wa_id": "919888888888"}])
    summary = _run(run_once(repo, bsp, org_id=ORG))
    # The immediate (offset 0) items should have been delivered.
    assert summary["playbook_sent"] >= 1
    fresh = repo.list_playbook_runs(org_id=ORG, playbook_id="pb1")[0]
    assert any(it.get("state") == "sent" for it in fresh["timeline"])


def test_scheduled_broadcast_activates_when_due():
    repo = MockOperatorRepository()
    bsp = MockBSP()
    b = repo.create_broadcast({"name": "later", "template_id": "t1", "category": "new_enquiry",
                               "scheduled_at": (utcnow() + timedelta(hours=1)).isoformat()}, org_id=ORG)
    assert b["status"] == "scheduled"
    # Not due yet.
    assert _run(run_once(repo, bsp, org_id=ORG))["broadcasts_activated"] == 0
    # Advance the dispatcher's clock past the scheduled time.
    later = utcnow() + timedelta(hours=2)
    assert _run(run_once(repo, bsp, org_id=ORG, now=later))["broadcasts_activated"] == 1
