"""Phase 7 Stage 1 — identity & unified timeline.

One contact + conversation per (phone, org); messages tagged by channel so call
and chat events share one timeline. (Bridge/webhook/triggers come in later stages.)
"""

from __future__ import annotations

import importlib
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

from fastapi.testclient import TestClient

from app.api.mock_data import MockOperatorRepository
from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app  # noqa: E402


# --- model + migration (no DB needed) --------------------------------------

def test_message_model_has_channel_with_check():
    from app.db.base import Base
    from app.db.models.message import CHANNELS

    assert CHANNELS == ("whatsapp", "voice")
    col = Base.metadata.tables["messages"].columns["channel"]
    assert col.nullable is False
    checks = {c.name for c in Base.metadata.tables["messages"].constraints if c.name}
    assert "ck_messages_channel_valid" in checks


def test_migration_0014_chains_from_0013():
    mod = importlib.import_module("app.db.migrations.versions.0014_messages_channel")
    assert mod.revision == "0014" and mod.down_revision == "0013"


# --- identity: one contact+conversation per (phone, org) -------------------

def test_resolve_dedupes_by_phone_regardless_of_formatting():
    repo = MockOperatorRepository()
    first = repo.resolve_contact_conversation("org-demo", "+91 98123 45000")
    assert first["created"] is True
    # Same number, different formatting -> same contact + conversation, not a new lead.
    again = repo.resolve_contact_conversation("org-demo", "919812345000")
    assert again["created"] is False
    assert again["contact_id"] == first["contact_id"]
    assert again["conversation_id"] == first["conversation_id"]


def test_resolve_is_org_scoped():
    repo = MockOperatorRepository()
    a = repo.resolve_contact_conversation("org-demo", "919812349999")
    b = repo.resolve_contact_conversation("org-other", "919812349999")
    assert a["contact_id"] != b["contact_id"]  # same number, different tenant => different contact


def test_resolve_rejects_empty_phone():
    repo = MockOperatorRepository()
    assert repo.resolve_contact_conversation("org-demo", "   ") is None


# --- unified timeline: voice + whatsapp on one thread ----------------------

def test_timeline_merges_voice_and_whatsapp_in_order():
    repo = MockOperatorRepository()
    res = repo.resolve_contact_conversation("org-demo", "919812345111")
    conv_id = res["conversation_id"]
    repo.record_channel_message(conv_id, channel="voice", direction="inbound",
                                body="Call summary: booked a demo.", org_id="org-demo")
    repo.record_channel_message(conv_id, channel="whatsapp", direction="outbound",
                                body="Thanks for the call — here's your recap.",
                                sent_by="agent_ai", org_id="org-demo")
    detail = repo.get_conversation(conv_id, org_id="org-demo")
    channels = [m["channel"] for m in detail["messages"]]
    assert channels == ["voice", "whatsapp"]  # appended in order, shared timeline
    assert detail["messages"][0]["body"].startswith("Call summary")


def test_record_channel_message_org_scoped():
    repo = MockOperatorRepository()
    res = repo.resolve_contact_conversation("org-demo", "919812345222")
    # Wrong org cannot write to the conversation.
    assert repo.record_channel_message(res["conversation_id"], channel="voice",
                                       direction="inbound", body="x", org_id="org-other") is None


# --- API: messages serialize a channel (defaults to whatsapp) --------------

def _client() -> TestClient:
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrf_token") or ""})
    return c


def test_api_messages_carry_channel():
    c = _client()
    detail = c.get("/api/conversations/conv1").json()
    assert detail["messages"], "seed conversation should have messages"
    assert all(m["channel"] == "whatsapp" for m in detail["messages"])
