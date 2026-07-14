"""Phase 7 Stage 3 — voice Smart Triggers (engine + live loop).

The full MOCK loop: a call.completed event fires a WhatsApp follow-up (start_sequence),
and a WhatsApp-side new_lead can place_call the MOCK voice client. Plus engine vocab,
per-action isolation, and the automations schema staying in lockstep.
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")
os.environ["VOICE_WEBHOOK_SECRET"] = "voice-test-secret"

from fastapi.testclient import TestClient

from app.api import deps
from app.automation import ACTIONS, TRIGGERS, Automation
from app.core.config import get_settings
from app.core.security import sign_voice_payload

get_settings.cache_clear()

from app.main import app  # noqa: E402

SECRET = "voice-test-secret"


# --- vocab + schema lockstep ------------------------------------------------

def test_engine_vocab_includes_voice():
    assert {"call_completed", "voice_intent"} <= set(TRIGGERS)
    assert {"place_call", "request_callback"} <= set(ACTIONS)


def test_model_vocab_matches_engine():
    from app.db.models.automation import ACTIONS as M_ACTIONS, TRIGGERS as M_TRIGGERS

    assert M_TRIGGERS == TRIGGERS and M_ACTIONS == ACTIONS


def test_migration_0015_chains_from_0014():
    import importlib

    mod = importlib.import_module("app.db.migrations.versions.0015_automations_voice_vocab")
    assert mod.revision == "0015" and mod.down_revision == "0014"


def test_meta_endpoint_exposes_voice_vocab():
    c = _client()
    meta = c.get("/api/automations/meta").json()
    assert "call_completed" in meta["triggers"] and "place_call" in meta["actions"]
    assert "sales_demo" in meta["purposes"]


# --- the live MOCK loop -----------------------------------------------------

def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def _signed_call_completed(event_id, phone, **data) -> tuple[bytes, dict]:
    body = {"event_id": event_id, "event_type": "call.completed",
            "occurred_at": "2026-06-28T10:24:00Z", "org_id": "org-demo", "version": "1.0",
            "data": {"call_id": "cl1", "phone": phone, "direction": "outbound",
                     "outcome": "completed", "agent": "ai", **data}}
    raw = json.dumps(body).encode()
    return raw, {"Content-Type": "application/json", "X-Voice-Signature-256": sign_voice_payload(raw, SECRET)}


def test_call_completed_fires_whatsapp_followup_sequence():
    """call.completed -> a 'call_completed -> start_sequence' trigger enrols THIS contact
    (the WhatsApp follow-up). Asserts the specific contact is enrolled (robust to the
    process-wide singleton state other tests share)."""
    c = _client()
    seq_id = next(s["id"] for s in c.get("/api/sequences").json() if s["key"] == "incomplete_form_nudge")

    # Admin creates the voice follow-up rule.
    created = c.post("/api/automations", json={
        "name": "Voice -> WhatsApp recap", "when": "call_completed", "then": "start_sequence",
        "params": {"sequence_key": "incomplete_form_nudge"},
    })
    assert created.status_code == 201

    raw, headers = _signed_call_completed("evt-loop-1", "+919812360001",
                                          transcript_summary="Booked.", disposition="appointment_booked")
    resp = TestClient(app).post("/api/webhooks/voice", content=raw, headers=headers)
    assert resp.status_code == 200
    fired = {f["action"] for f in resp.json()["automations_fired"]}
    assert "start_sequence" in fired
    contact_id = resp.json()["contact_id"]

    # The follow-up sequence now has an active enrollment for exactly this contact.
    enrollments = c.get(f"/api/sequences/{seq_id}/enrollments?state=active").json()
    assert any(e["contact_id"] == contact_id for e in enrollments)


def test_whatsapp_new_lead_places_mock_call():
    """A 'new_lead -> place_call' trigger calls the MOCK voice client when a lead is added."""
    c = _client()
    c.post("/api/automations", json={
        "name": "Call new leads", "when": "new_lead", "then": "place_call",
        "params": {"purpose": "sales_demo"},
    })
    voice = deps.get_voice_client()
    before = len(voice.placed_calls)
    c.post("/api/leads", json={"name": "Call Me", "phone": "919812360002"})
    # A sales_demo call was placed for this lead (other enabled rules may add more calls,
    # so assert the specific call rather than an exact count).
    new_calls = voice.placed_calls[before:]
    assert any(call.phone == "919812360002" and call.purpose == "sales_demo" for call in new_calls)


def test_voice_intent_dispatched_only_with_intent():
    c = _client()
    # A rule on voice_intent that moves the lead's stage.
    c.post("/api/automations", json={
        "name": "Hot voice intent", "when": "voice_intent", "then": "move_stage",
        "params": {"stage": "demo_scheduled"},
    })
    raw, headers = _signed_call_completed("evt-intent-1", "+919812360003",
                                          intent="book_demo", disposition="demo_requested")
    resp = TestClient(app).post("/api/webhooks/voice", content=raw, headers=headers)
    fired = {f["action"] for f in resp.json()["automations_fired"]}
    assert "move_stage" in fired  # voice_intent fired because intent was present


def test_failing_action_does_not_break_dispatch():
    """An action that errors is isolated — dispatch still returns and records it as not-ok."""
    from app.automation import AutomationEngine, InMemoryAutomationStore

    store = InMemoryAutomationStore()
    store.add(Automation(id="x", org_id="o1", name="boom", when="call_completed", then="place_call"))

    def explode(org, ctx, p):
        raise RuntimeError("voice down")

    engine = AutomationEngine(store=store, actions={"place_call": explode})
    fired = engine.dispatch("o1", "call_completed", {"phone": "+91"})  # must not raise
    assert fired and fired[0]["ok"] is False
