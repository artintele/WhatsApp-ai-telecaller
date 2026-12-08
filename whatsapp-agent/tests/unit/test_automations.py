"""Smart Triggers (When→Then automations): engine logic + API + live dispatch."""

from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

from fastapi.testclient import TestClient

from app.automation import Automation, AutomationEngine, InMemoryAutomationStore
from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app  # noqa: E402


# --- engine (pure logic) ----------------------------------------------------

def test_engine_fires_matching_enabled_rules_only():
    store = InMemoryAutomationStore()
    store.add(Automation(id="a1", org_id="o1", name="match", when="new_lead", then="start_sequence"))
    store.add(Automation(id="a2", org_id="o1", name="other-trigger", when="stage_changed", then="move_stage"))
    store.add(Automation(id="a3", org_id="o1", name="disabled", when="new_lead", then="stop_sequence", enabled=False))
    store.add(Automation(id="a4", org_id="o2", name="other-org", when="new_lead", then="start_sequence"))

    calls: list[tuple] = []
    engine = AutomationEngine(store=store, actions={
        "start_sequence": lambda org, ctx, p: calls.append((org, ctx, p)) or "ok",
        "move_stage": lambda org, ctx, p: "ok",
        "stop_sequence": lambda org, ctx, p: "ok",
    })

    fired = engine.dispatch("o1", "new_lead", {"contact_id": "c1"})
    assert len(fired) == 1 and fired[0]["automation_id"] == "a1" and fired[0]["ok"] is True
    assert calls == [("o1", {"contact_id": "c1"}, {})]


def test_engine_swallows_action_errors():
    store = InMemoryAutomationStore()
    store.add(Automation(id="boom", org_id="o1", name="boom", when="new_lead", then="start_sequence"))

    def explode(org, ctx, p):
        raise RuntimeError("downstream failed")

    engine = AutomationEngine(store=store, actions={"start_sequence": explode})
    fired = engine.dispatch("o1", "new_lead", {})  # must not raise
    assert fired[0]["ok"] is False


def test_store_toggle_and_delete():
    store = InMemoryAutomationStore()
    a = store.add(Automation(id="", org_id="o1", name="x", when="new_lead", then="start_sequence"))
    assert a.id  # auto-assigned
    store.toggle(a.id, False)
    assert store.get(a.id).enabled is False
    assert store.delete(a.id) is True
    assert store.get(a.id) is None


# --- API --------------------------------------------------------------------

def _client() -> TestClient:
    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    assert resp.status_code == 204
    client.headers.update({"X-CSRF-Token": client.cookies.get("csrf_token") or ""})
    return client


def test_meta_lists_vocab_and_sequences():
    meta = _client().get("/api/automations/meta").json()
    assert "new_lead" in meta["triggers"]
    assert "start_sequence" in meta["actions"]
    assert "new_lead" in meta["stages"]
    assert all("key" in s and "name" in s for s in meta["sequences"])


def test_crud_roundtrip():
    c = _client()
    seeded = c.get("/api/automations").json()
    assert any(a["when"] == "new_lead" for a in seeded)  # demo automation present

    created = c.post("/api/automations", json={
        "name": "Nudge on contact", "when": "stage_changed", "then": "move_stage",
        "params": {"stage": "demo_scheduled"},
    })
    assert created.status_code == 201
    aid = created.json()["id"]

    c.post(f"/api/automations/{aid}/toggle", json={"enabled": False})
    assert next(a for a in c.get("/api/automations").json() if a["id"] == aid)["enabled"] is False

    assert c.delete(f"/api/automations/{aid}").status_code == 204
    assert all(a["id"] != aid for a in c.get("/api/automations").json())


def test_create_rejects_bad_vocab():
    c = _client()
    assert c.post("/api/automations", json={"name": "x", "when": "nope", "then": "move_stage"}).status_code == 400
    assert c.post("/api/automations", json={"name": "x", "when": "new_lead", "then": "nope"}).status_code == 400


# --- persistence slice (model + migration, no DB needed) --------------------

def test_automation_model_schema_matches_engine_vocab():
    from app.automation import ACTIONS as ENGINE_ACTIONS, TRIGGERS as ENGINE_TRIGGERS
    from app.db.base import Base
    from app.db.models.automation import ACTIONS as MODEL_ACTIONS, TRIGGERS as MODEL_TRIGGERS

    # The DB model's vocab must stay in lockstep with the engine's.
    assert MODEL_TRIGGERS == ENGINE_TRIGGERS
    assert MODEL_ACTIONS == ENGINE_ACTIONS

    table = Base.metadata.tables["automations"]
    assert {"org_id", "name", "when_event", "then_action", "params", "enabled"} <= set(table.columns.keys())


def test_migration_0013_chains_from_head():
    import importlib

    mod = importlib.import_module("app.db.migrations.versions.0013_automations")
    assert mod.revision == "0013" and mod.down_revision == "0012"


def test_new_lead_dispatches_trigger_enrolling_contact():
    c = _client()
    # Demo automation: new_lead -> start_sequence(incomplete_form_nudge). Creating a
    # lead should enrol its contact, growing the sequence's active enrollment count.
    seq = next(s for s in c.get("/api/sequences").json() if s["key"] == "incomplete_form_nudge")
    before = seq["enrollments"]["active"]
    c.post("/api/leads", json={"name": "Trigger Test", "phone": "919800000123"})
    seq2 = next(s for s in c.get("/api/sequences").json() if s["key"] == "incomplete_form_nudge")
    assert seq2["enrollments"]["active"] == before + 1
