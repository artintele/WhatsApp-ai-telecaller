"""Phase 7 Stage 5 — CSV/import → call path.

Enabling the outbound pack makes every newly imported lead get a MOCK voice call,
reusing the importer's dedupe/normalize: duplicate or already-known numbers don't
re-fire, and a completed call starts the nurture sequence.
"""

from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

from fastapi.testclient import TestClient

from app.api import deps
from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app  # noqa: E402


def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def test_import_places_calls_for_new_leads_only():
    c = _client()
    c.post("/api/scenario-packs/outbound/enable")
    voice = deps.get_voice_client()

    # Pre-seed one existing contact so the import row for it is a dedupe (no new call).
    deps.get_repo().resolve_contact_conversation("org-demo", "919855000001")

    before = len(voice.placed_calls)
    resp = c.post("/api/leads/import", json={"rows": [
        {"name": "Asha", "phone": "919855000002"},     # new
        {"name": "Rohit", "phone": "+91 98550 00003"},  # new (normalized)
        {"name": "Dup", "phone": "919855000001"},        # existing -> deduped
        {"phone": ""},                                    # skipped
    ]})
    assert resp.status_code == 200
    assert resp.json()["created"] == 2                    # only the two genuinely new leads

    # Exactly two calls placed — the deduped and empty rows did not call.
    assert len(voice.placed_calls) == before + 2
    purposes = {call.purpose for call in voice.placed_calls[before:]}
    assert purposes == {"nurture"}
    phones = {call.phone for call in voice.placed_calls[before:]}
    # Calls use the normalized phone (leading '+' preserved when present in the source).
    assert phones == {"919855000002", "+919855000003"}


def test_import_without_pack_places_no_calls():
    c = _client()
    # (outbound pack may be enabled from another test; disable by deleting its call rule)
    for a in c.get("/api/automations").json():
        if a["when"] == "new_lead" and a["then"] == "place_call":
            c.post(f"/api/automations/{a['id']}/toggle", json={"enabled": False})
    voice = deps.get_voice_client()
    before = len(voice.placed_calls)
    c.post("/api/leads/import", json={"rows": [{"name": "NoCall", "phone": "919855111111"}]})
    assert len(voice.placed_calls) == before  # no enabled place_call rule -> no calls


def test_completed_call_starts_nurture_sequence():
    c = _client()
    c.post("/api/scenario-packs/outbound/enable")
    # Re-enable the call rule if a prior test toggled it off (idempotent enable won't).
    for a in c.get("/api/automations").json():
        if a["when"] == "new_lead" and a["then"] == "place_call":
            c.post(f"/api/automations/{a['id']}/toggle", json={"enabled": True})

    repo = deps.get_repo()
    res = repo.resolve_contact_conversation("org-demo", "919855222222")
    # Simulate the engine's call_completed -> start_sequence(csv_nurture) directly.
    engine = deps.get_automation_engine()
    engine.dispatch("org-demo", "call_completed",
                    {"conv_id": res["conversation_id"], "contact_id": res["contact_id"],
                     "phone": "919855222222"})
    seq_id = next(s["id"] for s in repo.list_sequences(org_id="org-demo") if s["key"] == "csv_nurture")
    assert any(e["contact_id"] == res["contact_id"] and e["sequence_id"] == seq_id
               for e in repo._enrollments.values())
