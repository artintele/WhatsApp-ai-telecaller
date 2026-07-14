"""Phase 7 Stage 2 — voice bridge + signed webhook.

Covers the bridge pieces (MockVoiceAgent, envelope parsing, idempotency store) and
the POST /api/webhooks/voice endpoint: signature rejection, idempotent redelivery,
identity resolution, and the voice message landing on the shared timeline.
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
# Hard-set so any get_settings() recompute in-process includes it.
os.environ["VOICE_WEBHOOK_SECRET"] = "voice-test-secret"

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import sign_voice_payload
from app.integrations.voice_bridge import (
    CallRequest,
    InMemoryIdempotencyStore,
    MockVoiceAgent,
    parse_event,
)

get_settings.cache_clear()

from app.main import app  # noqa: E402

SECRET = "voice-test-secret"


# --- bridge unit pieces -----------------------------------------------------

def test_mock_voice_agent_records_requests():
    agent = MockVoiceAgent()
    res = agent.place_call(CallRequest(request_id="r1", org_id="o1", phone="+9198",
                                       purpose="sales_demo", context={"x": 1}))
    assert res["accepted"] and res["call_id"].startswith("mock-call-")
    assert agent.placed_calls[0].purpose == "sales_demo"


def test_idempotency_store_dedupes():
    store = InMemoryIdempotencyStore()
    assert store.is_duplicate("e1") is False   # first time -> recorded
    assert store.is_duplicate("e1") is True     # second time -> duplicate
    assert store.is_duplicate("e2") is False


def test_parse_event_rejects_bad_envelopes():
    with pytest.raises(ValueError):
        parse_event({"event_type": "call.completed"})           # missing fields
    with pytest.raises(ValueError):
        parse_event({"event_id": "x", "event_type": "nope", "occurred_at": "t",
                     "org_id": "o", "version": "1.0", "data": {}})  # bad type
    ok = parse_event({"event_id": "x", "event_type": "call.completed", "occurred_at": "t",
                      "org_id": "o", "version": "1.0", "data": {"phone": "+91"}})
    assert ok.event_type == "call.completed"


# --- webhook ---------------------------------------------------------------

def _envelope(event_id: str, phone: str, **data) -> bytes:
    body = {"event_id": event_id, "event_type": "call.completed",
            "occurred_at": "2026-06-28T10:24:00Z", "org_id": "org-demo", "version": "1.0",
            "data": {"call_id": "cl1", "phone": phone, "direction": "outbound",
                     "outcome": "completed", "agent": "ai", **data}}
    return json.dumps(body).encode()


def _post(client: TestClient, raw: bytes, *, sign: bool = True, secret: str = SECRET):
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-Voice-Signature-256"] = sign_voice_payload(raw, secret)
    return client.post("/api/webhooks/voice", content=raw, headers=headers)


def _anon() -> TestClient:
    # No session cookie -> CSRF middleware stays out of the way (webhook is public).
    return TestClient(app)


def test_bad_signature_rejected():
    raw = _envelope("evt-badsig", "+919812300001")
    # tamper: sign a different body
    bad = {"Content-Type": "application/json", "X-Voice-Signature-256": sign_voice_payload(b"{}", SECRET)}
    resp = _anon().post("/api/webhooks/voice", content=raw, headers=bad)
    assert resp.status_code == 403
    # missing header entirely
    assert _post(_anon(), raw, sign=False).status_code == 403


def test_valid_event_records_on_timeline():
    raw = _envelope("evt-ok-1", "+919812300002", transcript_summary="Booked a demo for Tue.",
                    disposition="demo_requested")
    resp = _post(_anon(), raw)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["conversation_id"]

    # The voice summary is on the conversation's shared timeline.
    op = TestClient(app)
    op.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    detail = op.get(f"/api/conversations/{body['conversation_id']}").json()
    voice_msgs = [m for m in detail["messages"] if m["channel"] == "voice"]
    assert len(voice_msgs) == 1
    assert "demo" in voice_msgs[0]["body"].lower()


def test_duplicate_event_is_idempotent():
    raw = _envelope("evt-dup-1", "+919812300003", transcript_summary="Call one.")
    first = _post(_anon(), raw)
    assert first.status_code == 200 and first.json()["status"] == "ok"
    conv_id = first.json()["conversation_id"]

    second = _post(_anon(), raw)  # redelivery, same event_id
    assert second.status_code == 200 and second.json()["status"] == "duplicate"

    # Still exactly one voice message — the redelivery did not double-write.
    op = TestClient(app)
    op.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    detail = op.get(f"/api/conversations/{conv_id}").json()
    assert len([m for m in detail["messages"] if m["channel"] == "voice"]) == 1


def test_malformed_and_missing_phone():
    bad = json.dumps({"event_id": "e", "event_type": "call.completed", "occurred_at": "t",
                      "org_id": "org-demo", "version": "1.0", "data": {}}).encode()
    assert _post(_anon(), bad).status_code == 400  # no phone

    notjson = b"{not json"
    assert _post(_anon(), notjson).status_code == 400
