"""Opening lines — channel + sector openers, rendering, and use in the master prompt."""

from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

from fastapi.testclient import TestClient

from app.agent.openers import CHANNEL_OPENERS, channel_openers, render
from app.agent.responder import build_system_prompt
from app.agent.sector_packs import SECTORS
from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app  # noqa: E402


# --- rendering --------------------------------------------------------------

def test_render_fills_placeholders():
    out = render(CHANNEL_OPENERS["outbound_existing"], business_name="BGS", name="Asha")
    assert "BGS" in out and "Asha" in out and "{business_name}" not in out and "{name}" not in out


def test_channel_openers_all_rendered():
    rendered = channel_openers(business_name="BGS")
    assert set(rendered) == set(CHANNEL_OPENERS)
    assert all("{business_name}" not in v for v in rendered.values())


def test_voice_openers_are_emoji_free():
    # The inbound-call + missed-call lines are spoken; keep them emoji-free.
    for key in ("inbound_call", "missed_call", "are_you_a_bot"):
        assert all(ord(ch) < 0x2190 for ch in CHANNEL_OPENERS[key])


def test_every_sector_has_an_opener():
    assert all(p.opener for p in SECTORS.values())
    assert "{business_name}" in SECTORS["hospitals"].opener


# --- master prompt uses the opener -----------------------------------------

def test_prompt_includes_opener_greeting():
    p = build_system_prompt(business="BGS Hospital", role_mode="receptionist", lead_state="cold",
                            questions=[], context="", opener=SECTORS["hospitals"].opener)
    assert "open with something like" in p
    assert "BGS Hospital" in p and "appointment" in p


def test_prompt_without_opener_has_no_greeting_line():
    p = build_system_prompt(business="X", role_mode="sales", lead_state="cold",
                            questions=[], context="", opener="")
    assert "open with something like" not in p


# --- API --------------------------------------------------------------------

def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def test_openers_endpoint_fills_business_name():
    c = _client()
    # Read the current name rather than overwriting the shared seeded profile.
    name = c.get("/api/onboarding/profile").json().get("name") or "our business"
    body = c.get("/api/onboarding/openers").json()
    assert body["business_name"] == name
    assert name in body["channels"]["whatsapp_inbound"]
    assert all("{business_name}" not in v for v in body["channels"].values())


def test_apply_sector_sets_sector_opener():
    c = _client()
    # apply_sector merges (keeps name/locations) — non-destructive to other tests.
    c.post("/api/onboarding/sectors/travel/apply")
    body = c.get("/api/onboarding/openers").json()
    name = body["business_name"]
    assert body["sector"] == "travel"
    assert body["sector_opener"] and name in body["sector_opener"]
    assert "{business_name}" not in body["sector_opener"]
