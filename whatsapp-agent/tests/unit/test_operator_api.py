"""Operator API: auth required, MOCK data returned, no secrets leaked, mutations + WS."""

from __future__ import annotations

import os

# Settings are read at import time — provide required env (dummy DB/Redis, never used in MOCK).
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")  # mounts the MOCK simulate endpoints

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings

get_settings.cache_clear()

from app.main import app  # noqa: E402

SECRET_VALUES = (os.environ["SECRET_KEY"], os.environ["OPERATOR_PASSWORD"])


def _client(login: bool = True) -> TestClient:
    client = TestClient(app)
    if login:
        resp = client.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
        assert resp.status_code == 204
        # Echo the CSRF cookie as a header on subsequent mutations (double-submit).
        client.headers.update({"X-CSRF-Token": client.cookies.get("csrf_token") or ""})
    return client


# --- auth -------------------------------------------------------------------

def test_auth_required_without_session():
    assert TestClient(app).get("/api/conversations").status_code == 401


def test_login_rejects_bad_credentials():
    assert TestClient(app).post("/api/auth/login", json={"username": "operator", "password": "wrong"}).status_code == 401


def test_me_returns_operator_no_secrets():
    me = _client().get("/api/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["username"] == "operator" and body["role"] == "owner"  # env operator -> org owner
    assert body["org_id"] == "org-demo"


# --- reads return MOCK data -------------------------------------------------

def test_read_endpoints_return_data():
    c = _client()
    assert len(c.get("/api/conversations").json()) >= 1
    assert c.get("/api/conversations/conv1").json()["id"] == "conv1"
    assert len(c.get("/api/contacts").json()) >= 1
    assert c.get("/api/contacts/c1").json()["consent"]["opted_in"] is True
    assert len(c.get("/api/sequences").json()) >= 1
    assert c.get("/api/sequences/seq1/enrollments").json()
    assert len(c.get("/api/broadcasts").json()) >= 1
    assert len(c.get("/api/templates").json()) >= 1
    nums = c.get("/api/numbers").json()
    assert any(n["circuit_breaker"]["state"] == "paused" for n in nums)  # n3 cooling down
    overview = c.get("/api/analytics/overview").json()
    assert overview["totals"]["contacts"] >= 1 and "rates" in overview


def test_number_detail_exposes_quality_and_warmup_not_secrets():
    n = _client().get("/api/numbers/n1").json()
    assert n["quality_rating"] == "GREEN" and n["messaging_limit_tier"] == "TIER_10K"
    assert n["warmup"]["state"] == "active" and n["circuit_breaker"]["state"] == "ok"
    assert "api_key" not in n and "secret" not in str(n).lower()


def test_no_secret_values_in_any_response():
    c = _client()
    paths = ["/api/auth/me", "/api/conversations", "/api/conversations/conv1", "/api/contacts",
             "/api/contacts/c1", "/api/sequences", "/api/sequences/seq1", "/api/broadcasts",
             "/api/broadcasts/b1", "/api/templates", "/api/templates/t1", "/api/numbers",
             "/api/numbers/n1", "/api/analytics/overview"]
    blob = "".join(c.get(p).text for p in paths)
    for secret in SECRET_VALUES:
        assert secret not in blob


# --- mutations --------------------------------------------------------------

def test_human_takeover_and_reply():
    c = _client()
    detail = c.post("/api/conversations/conv1/takeover").json()
    assert detail["state"] == "handoff" and detail["assigned_to"] == "operator"

    reply = c.post("/api/conversations/conv1/reply", json={"text": "Hi, an agent here to help."})
    assert reply.status_code == 200
    body = reply.json()
    assert body["disposition"] == "sent"
    assert body["message"]["sent_by"] == "human:operator"


def test_ai_toggle_takeover_and_handback():
    c = _client()
    # Toggle AI off -> conversation reports ai_enabled False (bot silent; human replies).
    off = c.post("/api/conversations/conv1/ai", json={"enabled": False}).json()
    assert off["ai_enabled"] is False
    # Takeover also turns AI off.
    tk = c.post("/api/conversations/conv1/takeover").json()
    assert tk["state"] == "handoff" and tk["ai_enabled"] is False
    # Hand-back resumes autopilot, reopens, unassigns.
    hb = c.post("/api/conversations/conv1/handback").json()
    assert hb["ai_enabled"] is True and hb["state"] == "open" and hb["assigned_to"] is None


def test_conversation_stage_move_and_validation():
    c = _client()
    moved = c.post("/api/conversations/conv1/stage", json={"stage": "contacted"})
    assert moved.status_code == 200 and moved.json()["stage"] == "contacted"
    # Reflected in the list summary.
    convs = {x["id"]: x for x in c.get("/api/conversations").json()}
    assert convs["conv1"]["stage"] == "contacted"
    # Unknown stage rejected.
    assert c.post("/api/conversations/conv1/stage", json={"stage": "bogus"}).status_code == 400


def test_pipeline_create_assign_and_import():
    c = _client()
    # Manually add a lead -> new conversation at stage new_lead.
    created = c.post("/api/leads", json={"name": "Kiran", "phone": "919800000001"})
    assert created.status_code == 201
    cid = created.json()["id"]
    assert created.json()["stage"] == "new_lead"
    # Assign to a member, then move stage.
    assert c.post(f"/api/conversations/{cid}/assign", json={"member": "asha"}).json()["assigned_to"] == "asha"
    assert c.post(f"/api/conversations/{cid}/stage", json={"stage": "contacted"}).json()["stage"] == "contacted"
    # Bulk import.
    imp = c.post("/api/leads/import", json={"rows": [
        {"name": "A", "phone": "919800000002"}, {"name": "B", "phone": "919800000003"}, {"phone": ""}]})
    assert imp.json()["created"] == 2


def test_lead_endpoints_require_auth():
    assert TestClient(app).post("/api/leads", json={"phone": "1"}).status_code == 401


def test_neural_engine_tools_list_and_toggle():
    c = _client()
    tools = c.get("/api/tools").json()["tools"]
    keys = {t["key"] for t in tools}
    assert "sales_agent" in keys and "ai_calling" not in keys  # AI Calling is a separate agent
    # Admin can toggle + set email settings.
    off = c.put("/api/tools/auto_followup", json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    em = c.put("/api/tools/email_connect", json={"settings": {"from_address": "sales@acme.in"}})
    assert em.json()["settings"]["from_address"] == "sales@acme.in"
    assert c.put("/api/tools/nope", json={"enabled": True}).status_code == 404


def test_tools_toggle_is_admin_only():
    owner = _client()
    inv = owner.post("/api/team/members", json={"username": "tools_agent", "name": "T", "password": "pw", "role": "agent"})
    assert inv.status_code == 201
    agent = TestClient(app)
    agent.post("/api/auth/login", json={"username": "tools_agent", "password": "pw"})
    agent.headers.update({"X-CSRF-Token": agent.cookies.get("csrf_token") or ""})
    assert agent.get("/api/tools").status_code == 200          # read ok
    assert agent.put("/api/tools/bulk_message", json={"enabled": False}).status_code == 403  # mutate blocked


def test_pipeline_intelligence_overview():
    c = _client()
    body = c.get("/api/analytics/pipeline").json()
    assert {"total", "assigned", "unassigned", "stages", "in_pipeline"} <= set(body)
    assert set(body["stages"]) >= {"new_lead", "contacted", "closed_won"}
    assert body["total"] == sum(body["stages"].values())


def test_composer_sends_payment_link_and_location():
    c = _client()
    pay = c.post("/api/conversations/conv1/reply",
                 json={"kind": "payment_link", "amount": 499900, "description": "AI course"}).json()
    assert pay["message"]["type"] == "payment_link" and pay["message"]["body"].startswith("https://")
    loc = c.post("/api/conversations/conv1/reply", json={"kind": "location"}).json()
    assert loc["message"]["type"] == "location" and "google.com/maps" in loc["message"]["body"]


def test_typing_event_streams_over_ws():
    c = _client()
    with c.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["type"] == "connected"
        c.post("/api/conversations/conv1/typing", json={"state": "on"})
        evt = ws.receive_json()
        assert evt["type"] == "typing" and evt["payload"]["conversation_id"] == "conv1"


def test_playground_answers_from_kb_without_sending():
    c = _client()
    body = c.post("/api/playground/chat", json={"text": "course fee"}).json()
    assert body["sent"] is False                      # sandbox: nothing sent externally
    assert body["grounded"] is True and "4,999" in body["reply"]  # from org-demo KB
    assert body["citations"]


def test_playground_requires_auth():
    assert TestClient(app).post("/api/playground/chat", json={"text": "x"}).status_code == 401


def test_pause_resume_number_and_pause_broadcast_and_stop_enrollment():
    c = _client()
    assert c.post("/api/numbers/n1/pause").json()["status"] == "paused"
    assert c.post("/api/numbers/n1/resume").json()["status"] == "warming"
    assert c.post("/api/broadcasts/b1/pause").json()["status"] == "paused"
    assert c.post("/api/enrollments/e1/stop").json()["state"] == "cancelled"


def test_mutations_require_auth():
    assert TestClient(app).post("/api/numbers/n1/pause").status_code == 401


# --- websocket --------------------------------------------------------------

def test_ws_requires_auth():
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/api/ws") as ws:
            ws.receive_text()


def test_knowledge_fetch_is_org_scoped_with_citations():
    c = _client()
    r = c.post("/api/knowledge/fetch", json={"query": "course fee", "top_k": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["org_id"] == "org-demo" and body["chunks"]
    assert body["chunks"][0]["citation"]["source"]  # citations present
    # org-other's confidential content never leaks to an org-demo operator
    assert all("CONFIDENTIAL-ORG-OTHER" not in ch["content"] for ch in body["chunks"])


def test_knowledge_fetch_requires_auth():
    assert TestClient(app).post("/api/knowledge/fetch", json={"query": "x"}).status_code == 401


def test_public_org_page_renders_safely_and_editor_requires_auth():
    c = _client()
    # Editor (operator-auth) stores markdown containing an injection attempt.
    put = c.put("/api/org-page", json={
        "slug": "demo-offers", "title": "Offers",
        "markdown": "# Hi\n\n<script>alert('xss')</script>\n\nSee [us](https://artintele.ai).",
    })
    assert put.status_code == 200

    # Public page renders sanitized HTML — no executable script.
    page = TestClient(app).get("/p/demo-offers")
    assert page.status_code == 200
    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text
    assert "#6E56CF" in page.text  # styled in the artintele palette

    # Unknown slug -> 404; editor without a session -> 401.
    assert TestClient(app).get("/p/nope").status_code == 404
    assert TestClient(app).put("/api/org-page", json={"slug": "x", "title": "x", "markdown": "x"}).status_code == 401


def test_requests_carry_trace_id_header():
    r = TestClient(app).get("/health")
    assert r.status_code == 200 and r.headers.get("x-request-id")


def test_deliverability_sla_endpoint():
    body = _client().get("/api/analytics/deliverability").json()
    assert body["org_id"] == "org-demo" and body["numbers"]
    assert all("block_rate" in n and "delivery_rate" in n for n in body["numbers"])


def test_billing_summary_endpoint():
    body = _client().get("/api/billing/summary").json()
    assert body["plan"] == "outcome_based" and body["currency"] == "INR"
    # seeded org-demo has 1 qualified_lead @ 100.
    assert body["total"] == "100"


def test_onboarding_ingest_text_and_sources():
    c = _client()
    r = c.post("/api/onboarding/ingest/text",
               json={"label": "policy", "text": "Our refund policy: full refund within 7 days. Support hours 9-7."})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "embedded" and body["chunks"] >= 1
    # The ingested chunk is retrievable via the same knowledge_fetch the agent uses.
    fetched = c.post("/api/knowledge/fetch", json={"query": "refund policy support hours", "top_k": 5}).json()
    assert any("refund" in ch["content"].lower() for ch in fetched["chunks"])
    # Listed with per-source status.
    srcs = c.get("/api/onboarding/sources").json()["sources"]
    assert any(s["kind"] == "text" and s["status"] == "embedded" for s in srcs)


def test_onboarding_rejects_ssrf_url():
    r = _client().post("/api/onboarding/ingest/url", json={"url": "http://169.254.169.254/latest/meta-data/"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_onboarding_profile_roundtrip():
    c = _client()
    put = c.put("/api/onboarding/profile", json={
        "name": "Acme", "details": "We sell widgets.", "hours": {"mon": "9-6"},
        "qualification_questions": ["What's your budget?", "Team size?"],
        "ai_reply_delay_seconds": 3,
        "locations": [{"label": "HQ", "address": "1 MG Road", "lat": 12.97, "lng": 77.59}]})
    assert put.status_code == 200 and put.json()["org_id"] == "org-demo"
    got = c.get("/api/onboarding/profile").json()
    assert got["name"] == "Acme" and got["locations"][0]["label"] == "HQ"
    assert got["qualification_questions"] == ["What's your budget?", "Team size?"]
    assert got["ai_reply_delay_seconds"] == 3


def test_partial_profile_update_preserves_unsent_fields():
    """A partial PUT must merge, not replace — updating one field keeps the rest
    (regression: a bare {role_mode} PUT used to wipe locations/hours)."""
    c = _client()
    c.put("/api/onboarding/profile", json={
        "name": "Keep Co", "hours": {"mon": "9-6"},
        "locations": [{"label": "HQ", "address": "1 MG Road"}]})
    # Send ONLY role_mode — nothing else.
    c.put("/api/onboarding/profile", json={"role_mode": "receptionist"})
    got = c.get("/api/onboarding/profile").json()
    assert got["role_mode"] == "receptionist"
    assert got["locations"][0]["label"] == "HQ"   # preserved, not wiped
    assert got["hours"] == {"mon": "9-6"} and got["name"] == "Keep Co"


def test_onboarding_requires_auth():
    assert TestClient(app).post("/api/onboarding/ingest/text", json={"text": "x"}).status_code == 401


def test_channels_capability_listing():
    body = _client().get("/api/channels").json()
    assert body["org_id"] == "org-demo"
    chans = {c["channel"] for c in body["channels"]}
    assert {"whatsapp", "sms", "voice"} <= chans
    wa = next(c for c in body["channels"] if c["channel"] == "whatsapp")
    assert wa["requires_open_window"] is True and wa["supports_template"] is True


def test_channels_preview_explains_decision():
    c = _client()
    # In-window healthy -> WhatsApp.
    wa = c.post("/api/channels/preview", json={"whatsapp_window_open": True}).json()
    assert wa["channel"] == "whatsapp" and not wa["fallback"]
    # Cooling number -> SMS fallback.
    fb = c.post("/api/channels/preview", json={"whatsapp_window_open": True, "whatsapp_healthy": False}).json()
    assert fb["channel"] == "sms" and fb["fallback"]
    # Distress text -> voice + human escalation.
    esc = c.post("/api/channels/preview", json={"whatsapp_window_open": True, "text": "this is a scam, fraud"}).json()
    assert esc["channel"] == "voice" and esc["escalate_to_human"]


def test_outcomes_analytics_endpoint():
    body = _client().get("/api/analytics/outcomes").json()
    assert body["summary"]["total"] >= 1
    assert "qualified_lead" in body["summary"]["by_type"]


def test_protection_analytics_endpoint():
    body = _client().get("/api/analytics/protection").json()
    assert "summary" in body and "recent" in body
    assert "total" in body["summary"]


def test_rotation_team_assign_and_list():
    c = _client()
    team = c.get("/api/team").json()
    assert len(team) >= 1 and all("id" in m and "name" in m for m in team)

    assigned = c.post("/api/leads/contact-xyz/assign", json={}).json()
    assert assigned["member_id"] is not None and assigned["reason"].endswith("round_robin")

    listing = c.get("/api/assignments").json()
    assert any(a["lead_key"] == "contact-xyz" for a in listing)


def test_create_broadcast_and_sequence():
    c = _client()
    b = c.post("/api/broadcasts", json={"name": "Pilot", "vertical": "education", "template_id": "t1"})
    assert b.status_code == 201 and b.json()["status"] == "running"
    s = c.post("/api/sequences", json={"key": "pay_nudge", "name": "Payment nudge", "steps": []})
    assert s.status_code == 201 and s.json()["key"] == "pay_nudge"


def test_mock_simulate_inbound_classifies_language_and_emotion():
    r = _client().post("/api/mock/conversations/conv1/inbound", json={"text": "ye to dhokha hai, paisa wapas"})
    assert r.status_code == 200
    body = r.json()
    assert body["direction"] == "inbound" and body["emotion"] == "frustrated"


def test_playground_handles_transient_provider_error_gracefully(monkeypatch):
    import httpx

    from app.api import deps

    class _Boom:
        async def chat(self, *, org_id, text, history=None):
            req = httpx.Request("POST", "http://x")
            raise httpx.HTTPStatusError("overloaded", request=req,
                                        response=httpx.Response(503, request=req))

    monkeypatch.setattr(deps, "_playground", _Boom())
    r = _client().post("/api/playground/chat", json={"text": "hi"})
    assert r.status_code == 200                       # not a raw 502 error dump
    assert "moment" in r.json()["reply"].lower()       # human, retryable line


def test_playground_surfaces_real_config_error(monkeypatch):
    from app.api import deps

    class _BadKey:
        async def chat(self, *, org_id, text, history=None):
            raise RuntimeError("invalid api key")

    monkeypatch.setattr(deps, "_playground", _BadKey())
    r = _client().post("/api/playground/chat", json={"text": "hi"})
    assert r.status_code == 502 and "AI provider error" in r.json()["detail"]


def test_mock_simulate_inbound_triggers_ai_reply():
    c = _client()
    # Fresh lead on autopilot -> a simulated (non-hot) inbound gets a grounded AI reply.
    # A neutral question stays on autopilot; a hot/buy-intent message would escalate instead.
    conv_id = c.post("/api/leads", json={"name": "Sim", "phone": "919857000001"}).json()["id"]
    c.post(f"/api/mock/conversations/{conv_id}/inbound", json={"text": "what are your timings?"})
    msgs = c.get(f"/api/conversations/{conv_id}").json()["messages"]
    ai = [m for m in msgs if m["direction"] == "outbound" and m["sent_by"] == "agent_ai"]
    assert len(ai) == 1 and ai[0]["channel"] == "whatsapp"


def test_mock_simulate_inbound_silent_when_ai_off():
    c = _client()
    conv_id = c.post("/api/leads", json={"name": "Silent", "phone": "919857000002"}).json()["id"]
    c.post(f"/api/conversations/{conv_id}/ai", json={"enabled": False})  # human takes over
    c.post(f"/api/mock/conversations/{conv_id}/inbound", json={"text": "what are the fees?"})
    msgs = c.get(f"/api/conversations/{conv_id}").json()["messages"]
    assert not [m for m in msgs if m["direction"] == "outbound" and m["sent_by"] == "agent_ai"]


def test_mock_simulate_quality_dip_and_block_spike():
    c = _client()
    dip = c.post("/api/mock/numbers/n2/quality-dip").json()
    assert dip["status"] == "paused" and dip["quality_rating"] == "RED"
    bid = c.post("/api/broadcasts", json={"name": "Spike", "vertical": "education", "template_id": "t1"}).json()["id"]
    spike = c.post(f"/api/mock/broadcasts/{bid}/block-spike").json()
    assert spike["status"] == "paused" and spike["rates"]["block"] >= 0.05


def test_ws_streams_live_update_on_reply():
    c = _client()
    with c.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["type"] == "connected"
        c.post("/api/conversations/conv2/reply", json={"text": "live update test"})
        event = ws.receive_json()
        assert event["type"] == "message"
        assert event["payload"]["conversation_id"] == "conv2"


def test_create_template_enters_pending_with_param_count():
    c = _client()
    created = c.post("/api/templates", json={
        "name": "demo_reminder", "language": "en", "category": "UTILITY",
        "body_text": "Hi {{1}}, your demo is at {{2}}.",
    })
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "PENDING"  # awaits Meta approval
    assert body["components_summary"] == "body(2 param)"
    # The new template now shows up in the list.
    assert any(t["name"] == "demo_reminder" for t in c.get("/api/templates").json())
