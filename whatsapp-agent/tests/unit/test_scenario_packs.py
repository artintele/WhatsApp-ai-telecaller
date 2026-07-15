"""Phase 7 Stage 4 — per-vertical scenario packs.

Enabling a pack seeds its sequences + triggers; then voice/WhatsApp events drive the
playbook: hospital confirm+reminders (appointment-anchored), match filtering, sales
demo call+recap, and the generic talk-to-support callback.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")
os.environ["VOICE_WEBHOOK_SECRET"] = "voice-test-secret"

from fastapi.testclient import TestClient

from app.api import deps
from app.core.config import get_settings
from app.core.security import sign_voice_payload

get_settings.cache_clear()

from app.main import app  # noqa: E402

SECRET = "voice-test-secret"
APPT = "2026-06-29T09:30:00+05:30"


def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def _call_completed(event_id, phone, **data) -> tuple[bytes, dict]:
    body = {"event_id": event_id, "event_type": "call.completed",
            "occurred_at": "2026-06-28T10:24:00Z", "org_id": "org-demo", "version": "1.0",
            "data": {"call_id": "cl1", "phone": phone, "direction": "outbound",
                     "outcome": "completed", "agent": "ai", **data}}
    raw = json.dumps(body).encode()
    return raw, {"Content-Type": "application/json", "X-Voice-Signature-256": sign_voice_payload(raw, SECRET)}


def _enrollment_for(contact_id, sequence_key):
    repo = deps.get_repo()
    seq_id = next(s["id"] for s in repo.list_sequences(org_id="org-demo") if s["key"] == sequence_key)
    return next((e for e in repo._enrollments.values()
                 if e["contact_id"] == contact_id and e["sequence_id"] == seq_id), None)


# --- pack listing + enable --------------------------------------------------

def test_list_and_enable_pack_is_idempotent():
    c = _client()
    packs = {p["key"]: p for p in c.get("/api/scenario-packs").json()}
    assert {"hospital", "sales", "education", "generic"} <= set(packs)

    r1 = c.post("/api/scenario-packs/hospital/enable")
    # confirm-on-booked + confirm-call-after-chat-booking + stop-on-cancellation
    assert r1.status_code == 201 and r1.json()["automations_created"] == 3
    # Now shows enabled, and re-enabling creates nothing new.
    assert next(p for p in c.get("/api/scenario-packs").json() if p["key"] == "hospital")["enabled"]
    r2 = c.post("/api/scenario-packs/hospital/enable")
    assert r2.json()["automations_created"] == 0 and r2.json()["sequences_created"] == 0


def test_enable_unknown_pack_404():
    assert _client().post("/api/scenario-packs/nope/enable").status_code == 404


# --- hospital: booked call -> confirm + anchored reminders ------------------

def test_hospital_pack_anchors_reminders_to_appointment():
    c = _client()
    c.post("/api/scenario-packs/hospital/enable")
    raw, headers = _call_completed("evt-hosp-1", "+919812370001",
                                   disposition="appointment_booked",
                                   structured={"appointment_time": APPT})
    resp = TestClient(app).post("/api/webhooks/voice", content=raw, headers=headers)
    assert resp.status_code == 200
    contact_id = resp.json()["contact_id"]

    enr = _enrollment_for(contact_id, "appt_confirm_reminders")
    assert enr is not None
    appt = datetime.fromisoformat(APPT)
    # step 0 = immediate confirmation (enrollment-relative); steps 1/2 anchored T-24h / T-2h.
    assert enr["schedule"][1] == appt - timedelta(hours=24)
    assert enr["schedule"][2] == appt - timedelta(hours=2)


def test_hospital_match_skips_non_booked_calls():
    c = _client()
    c.post("/api/scenario-packs/hospital/enable")
    raw, headers = _call_completed("evt-hosp-2", "+919812370002", disposition="no_answer")
    resp = TestClient(app).post("/api/webhooks/voice", content=raw, headers=headers)
    # match {disposition: appointment_booked} fails -> no confirmation enrollment.
    assert _enrollment_for(resp.json()["contact_id"], "appt_confirm_reminders") is None


# --- sales: demo intent -> call, demo-requested -> recap --------------------

def test_sales_pack_calls_and_recaps():
    c = _client()
    c.post("/api/scenario-packs/sales/enable")
    voice = deps.get_voice_client()
    before = len(voice.placed_calls)
    raw, headers = _call_completed("evt-sales-1", "+919812370003",
                                   intent="demo", disposition="demo_requested")
    resp = TestClient(app).post("/api/webhooks/voice", content=raw, headers=headers)
    contact_id = resp.json()["contact_id"]
    # voice_intent(demo) -> place_call; call_completed(demo_requested) -> demo_recap sequence.
    assert len(voice.placed_calls) == before + 1
    assert _enrollment_for(contact_id, "demo_recap") is not None


# --- generic: talk-to-support -> request_callback ---------------------------

def test_generic_pack_requests_callback_on_support_message():
    c = _client()
    c.post("/api/scenario-packs/generic/enable")
    voice = deps.get_voice_client()
    before = len(voice.callbacks)
    # conv1 is a seeded org-demo conversation.
    c.post("/api/mock/conversations/conv1/inbound", json={"text": "Can I talk to a human agent please?"})
    assert len(voice.callbacks) == before + 1


def test_generic_pack_ignores_normal_message():
    c = _client()
    c.post("/api/scenario-packs/generic/enable")
    voice = deps.get_voice_client()
    before = len(voice.callbacks)
    c.post("/api/mock/conversations/conv1/inbound", json={"text": "What are your fees?"})
    assert len(voice.callbacks) == before  # no support intent -> no callback
