"""Follow-up wiring: sector hot-terms boost buy-intent, classifier-driven
whatsapp_intent, and the existing-customer upsell pack."""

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
from app.sales.buy_intent import (
    clear_hot_terms,
    clear_thresholds,
    evaluate,
    set_org_hot_terms,
    set_org_threshold,
)

get_settings.cache_clear()

from app.main import app  # noqa: E402


# --- sector hot terms boost buy-intent (item 3) ----------------------------

def test_sector_hot_terms_boost_score():
    clear_hot_terms()
    clear_thresholds()
    set_org_threshold("org-x", 0.3)
    msg = "do you deliver by friday"          # neutral on its own
    assert evaluate("org-x", msg).is_buy_intent is False
    set_org_hot_terms("org-x", ["deliver by", "in stock"])
    d = evaluate("org-x", msg)                 # now hits a sector hot term -> boosted
    assert d.is_buy_intent is True
    assert any(s.startswith("sector:") for s in d.signals)
    clear_hot_terms()
    clear_thresholds()


def test_apply_sector_makes_scorer_sector_aware():
    c = _client()
    c.post("/api/onboarding/sectors/hardware/apply")
    # "bulk" / "in stock" are hardware hot terms -> the score is boosted for this org.
    scored = c.post("/api/buy-intent/score", json={"text": "do you have it in stock for a bulk order"}).json()
    assert any(s.startswith("sector:") for s in scored["signals"])
    clear_hot_terms()


# --- existing-customer upsell pack (item 4) --------------------------------

def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def _enrolled(contact_id, sequence_key):
    repo = deps.get_repo()
    seq_id = next((s["id"] for s in repo.list_sequences(org_id="org-demo")
                   if s["key"] == sequence_key), None)
    return seq_id is not None and any(
        e["contact_id"] == contact_id and e["sequence_id"] == seq_id
        for e in repo._enrollments.values())


def test_existing_customer_inbound_starts_upsell():
    c = _client()
    c.post("/api/scenario-packs/existing_upsell/enable")
    # conv1 is a seeded conversation WITH history -> the contact is "existing".
    c.post("/api/mock/conversations/conv1/inbound", json={"text": "Hi again, checking in"})
    assert _enrolled("c1", "renewal_upsell")


def test_new_lead_normal_message_does_not_upsell():
    c = _client()
    c.post("/api/scenario-packs/existing_upsell/enable")
    lead = c.post("/api/leads", json={"name": "Newbie", "phone": "919856000001"}).json()
    # Fresh conversation, no support keyword -> not existing, no whatsapp_intent.
    c.post(f"/api/mock/conversations/{lead['id']}/inbound", json={"text": "what are your fees?"})
    assert not _enrolled(lead["contact_id"], "renewal_upsell")


def test_support_keyword_still_fires_generic_callback():
    c = _client()
    c.post("/api/scenario-packs/generic/enable")
    voice = deps.get_voice_client()
    before = len(voice.callbacks)
    c.post("/api/mock/conversations/conv1/inbound", json={"text": "please connect me to a human agent"})
    assert len(voice.callbacks) == before + 1   # intent=support -> request_callback
