"""Phase 6: per-org buy-intent threshold tuning.

Covers the scorer (monotonic over buying signals), the per-org threshold registry
(override + isolation + validation), the evaluator decision flipping around the
threshold, the console API (RBAC on PUT), and the inbound wiring that escalates a
hot lead to a human once it crosses the org threshold.
"""

from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings

get_settings.cache_clear()

from app.api import deps  # noqa: E402
from app.main import app  # noqa: E402
from app.sales.buy_intent import (  # noqa: E402
    DEFAULT_THRESHOLD,
    BuyIntentEvaluator,
    RuleBasedBuyIntentScorer,
    clear_thresholds,
    evaluate,
    set_org_threshold,
    threshold_for,
)


@pytest.fixture(autouse=True)
def _isolate():
    """Reset per-org thresholds and the shared MOCK repo around every test."""
    clear_thresholds()
    deps._repo = None
    yield
    clear_thresholds()
    deps._repo = None


def _login(username="operator", password="op-pass-123") -> TestClient:
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": username, "password": password}).status_code == 204
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


# --- scorer ------------------------------------------------------------------

def test_scorer_is_monotonic_over_buying_signals():
    s = RuleBasedBuyIntentScorer()
    ready = s.score("I want to buy now, enroll me").score
    price = s.score("what is the fee, any discount?").score
    interested = s.score("tell me more details").score
    neutral = s.score("hello there").score
    assert ready > price > interested > neutral == 0.0
    # A complaint is never buy-intent.
    assert s.score("this is a fraud, terrible service").score == 0.0


def test_scorer_reports_emotion_and_signals():
    r = RuleBasedBuyIntentScorer().score("I want to enroll and pay now")
    assert r.emotion == "ready_to_buy" and r.intent == "purchase"
    assert r.signals  # matched keywords surfaced for the tester UI


# --- threshold registry ------------------------------------------------------

def test_threshold_default_override_and_isolation():
    assert threshold_for("org-a") == DEFAULT_THRESHOLD
    set_org_threshold("org-a", 0.3)
    assert threshold_for("org-a") == 0.3
    assert threshold_for("org-b") == DEFAULT_THRESHOLD  # other orgs untouched


@pytest.mark.parametrize("bad", [-0.1, 1.1, 2.0])
def test_threshold_rejects_out_of_range(bad):
    with pytest.raises(ValueError):
        set_org_threshold("org-a", bad)


def test_decision_flips_around_threshold():
    ev = BuyIntentEvaluator(RuleBasedBuyIntentScorer())
    text = "what is the fee, any discount?"  # price_sensitive -> ~0.55
    set_org_threshold("org-x", 0.9)
    assert ev.evaluate("org-x", text).is_buy_intent is False
    set_org_threshold("org-x", 0.4)
    assert ev.evaluate("org-x", text).is_buy_intent is True


# --- console API + RBAC ------------------------------------------------------

def test_config_get_and_admin_put():
    c = _login()
    assert c.get("/api/buy-intent/config").json()["threshold"] == DEFAULT_THRESHOLD
    put = c.put("/api/buy-intent/config", json={"threshold": 0.25})
    assert put.status_code == 200 and put.json()["threshold"] == 0.25
    assert threshold_for("org-demo") == 0.25


def test_score_endpoint_returns_decision():
    c = _login()
    body = c.post("/api/buy-intent/score", json={"text": "I want to buy now"}).json()
    assert body["is_buy_intent"] is True and body["score"] > 0.6
    assert body["emotion"] == "ready_to_buy" and "buy" in body["signals"]


def test_agent_cannot_change_threshold():
    owner = _login()
    inv = owner.post("/api/team/members",
                     json={"username": "bi-agent", "name": "A", "password": "pw", "role": "agent"})
    assert inv.status_code == 201
    agent = _login("bi-agent", "pw")
    # Agent may preview (GET/score) but not tune (PUT) the threshold.
    assert agent.get("/api/buy-intent/config").status_code == 200
    assert agent.post("/api/buy-intent/score", json={"text": "fee?"}).status_code == 200
    assert agent.put("/api/buy-intent/config", json={"threshold": 0.1}).status_code == 403


# --- inbound wiring: a hot lead escalates ------------------------------------

def test_inbound_buy_intent_escalates_when_threshold_crossed():
    c = _login()
    c.put("/api/buy-intent/config", json={"threshold": 0.4})  # flag price-sensitive too
    msg = c.post("/api/mock/conversations/conv1/inbound",
                 json={"text": "I want to enroll now, how do I pay?"}).json()
    assert msg["buy_intent"]["is_buy_intent"] is True
    # Crossing the threshold routes the hot lead to a human (open -> handoff).
    assert c.get("/api/conversations/conv1").json()["state"] == "handoff"


def test_inbound_below_threshold_stays_on_autopilot():
    c = _login()
    c.put("/api/buy-intent/config", json={"threshold": 0.95})  # only the very hottest flag
    msg = c.post("/api/mock/conversations/conv1/inbound",
                 json={"text": "what is the fee?"}).json()
    assert msg["buy_intent"]["is_buy_intent"] is False
    assert c.get("/api/conversations/conv1").json()["state"] == "open"


def test_module_evaluate_uses_org_threshold():
    set_org_threshold("org-demo", 0.5)
    d = evaluate("org-demo", "tell me more details")  # interested ~0.35 < 0.5
    assert d.is_buy_intent is False and d.threshold == 0.5
