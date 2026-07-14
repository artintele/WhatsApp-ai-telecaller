"""Multi-sector training: master prompt (role_mode + lead-state), responder
self-detection, and sector packs (list + apply onto the org profile)."""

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

from app.agent.responder import ROLE_GOALS, SalesResponder, build_system_prompt
from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app  # noqa: E402


# --- master prompt (Part A/B) ----------------------------------------------

def test_prompt_specializes_by_role_and_lead_state():
    p = build_system_prompt(business="Acme", role_mode="receptionist", lead_state="hot",
                            questions=["What date?"], context="Hours: 9-5")
    assert "working as a receptionist" in p
    assert ROLE_GOALS["receptionist"] in p
    assert "HOT" in p                       # lead-state guidance present
    assert "ONLY from the CONTEXT" in p      # grounding rule
    assert "What date?" in p                 # qualification woven in
    assert "Hours: 9-5" in p                 # context included


def test_prompt_defaults_unknown_role_and_state():
    p = build_system_prompt(business="X", role_mode="bogus", lead_state="bogus",
                            questions=[], context="")
    assert ROLE_GOALS["sales"] in p          # unknown role -> sales
    assert "COLD" in p                        # unknown state -> cold


# --- responder self-detects role_mode + lead_state -------------------------

class _CaptureClient:
    def __init__(self):
        self.system = None

    async def complete(self, *, system, user, temperature, history=None):
        self.system = system
        return "ok"


@pytest.mark.asyncio
async def test_responder_uses_profile_role_and_detects_hot():
    client = _CaptureClient()

    def profiles():
        return {"org-demo": {"name": "Acme", "role_mode": "owner",
                             "qualification_questions": ["Budget?"]}}

    r = SalesResponder(client=client, profiles=profiles)
    await r("I want to buy now, ready to pay", [], "org-demo")
    assert "working as a owner" in client.system
    assert ROLE_GOALS["owner"] in client.system
    assert "HOT" in client.system            # buy-intent on the message -> hot


@pytest.mark.asyncio
async def test_responder_existing_flag_overrides_state():
    client = _CaptureClient()
    r = SalesResponder(client=client, profiles=lambda: {"org-demo": {"name": "Acme"}})
    await r("just browsing", [], "org-demo", is_existing=True)
    assert "EXISTING customer" in client.system


# --- sector packs API (Part C) ---------------------------------------------

def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def test_list_sectors():
    sectors = {s["key"]: s for s in _client().get("/api/onboarding/sectors").json()}
    assert {"hospitals", "schools", "realestate", "generic"} <= set(sectors)
    assert sectors["hospitals"]["role_mode"] == "receptionist"
    assert sectors["hospitals"]["qualification_questions"]


def test_apply_sector_seeds_profile():
    c = _client()
    applied = c.post("/api/onboarding/sectors/hospitals/apply").json()
    assert applied["role_mode"] == "receptionist"
    assert applied["sector"] == "hospitals"
    assert any("department" in q.lower() for q in applied["qualification_questions"])
    # Persisted: a subsequent profile GET reflects it.
    prof = c.get("/api/onboarding/profile").json()
    assert prof["role_mode"] == "receptionist" and prof["sector"] == "hospitals"


def test_apply_unknown_sector_404():
    assert _client().post("/api/onboarding/sectors/nope/apply").status_code == 404


def test_profile_round_trips_role_mode():
    c = _client()
    saved = c.put("/api/onboarding/profile", json={"name": "Acme", "role_mode": "marketing"}).json()
    assert saved["role_mode"] == "marketing"
