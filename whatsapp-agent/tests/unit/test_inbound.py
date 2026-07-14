"""Stage 0B: WhatsApp inbound loop (message -> reply, status -> quality) + webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")
os.environ.setdefault("WHATSAPP_WEBHOOK_APP_SECRET", "wa-test-secret")
os.environ.setdefault("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "wa-verify")

from fastapi.testclient import TestClient  # noqa: E402

from app.antiban.quality_watch import InMemoryQualityRepository  # noqa: E402
from app.bsp.providers.mock import MockBSP  # noqa: E402
from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.main import app  # noqa: E402
from app.services.inbound import InboundProcessor, InMemoryInboundRepo, MockReplyEngine  # noqa: E402


def _proc(*, reply_engine=None, quality_repo=None, numbers=None, idempotency=None):
    repo = InMemoryInboundRepo()
    if numbers:
        repo.numbers.update(numbers)
    bsp = MockBSP()
    proc = InboundProcessor(repo=repo, bsp=bsp, reply_engine=reply_engine or MockReplyEngine(),
                            org_resolver=lambda pn: "org-x", quality_repo=quality_repo,
                            idempotency=idempotency)
    return proc, repo, bsp


def _inbound_body(text: str, *, wamid: str = "wamid.in1", field: str | None = None):
    change = {"value": {
        "metadata": {"phone_number_id": "PN1"},
        "contacts": [{"wa_id": "919812345670", "profile": {"name": "Asha"}}],
        "messages": [{"from": "919812345670", "id": wamid, "type": "text", "text": {"body": text}}],
    }}
    if field is not None:
        change["field"] = field
    return {"entry": [{"changes": [change]}]}


def _echo_body(text: str, *, to: str = "919812345670", wamid: str = "wamid.echo1"):
    """Coexistence echo: a message the business sent from the WhatsApp Business app."""
    return {"entry": [{"changes": [{"field": "smb_message_echoes", "value": {
        "metadata": {"phone_number_id": "PN1"},
        "message_echoes": [{"from": "PN1", "to": to, "id": wamid, "type": "text",
                            "text": {"body": text}}],
    }}]}]}


async def test_inbound_message_replies_and_persists_org_scoped():
    proc, repo, bsp = _proc()
    res = await proc.process(_inbound_body("hi there"))

    assert res["results"][0]["action"] == "replied"
    contact = repo.contacts[("org-x", "919812345670")]
    assert contact.org_id == "org-x" and contact.is_opted_in is True  # service opt-in recorded
    conv = repo.conversations[str(contact.id)]
    assert conv.window_expires_at is not None                          # 24h window refreshed
    assert [m["direction"] for m in repo.messages] == ["inbound", "outbound"]
    assert len(bsp.sent) == 1 and bsp.sent[0]["type"] == "text"


async def test_inbound_stop_unsubscribes_and_does_not_reply():
    proc, repo, bsp = _proc()
    res = await proc.process(_inbound_body("STOP"))

    assert res["results"][0]["action"] == "opted_out"
    contact = repo.contacts[("org-x", "919812345670")]
    assert contact.is_unsubscribed is True
    assert any(e.event_type == "stop" for e in repo.consent_events)
    assert bsp.sent == []  # no reply sent


async def test_inbound_handoff_does_not_send():
    engine = SimpleNamespace(answer=lambda *a, **k: _handoff())
    proc, repo, bsp = _proc(reply_engine=engine)
    res = await proc.process(_inbound_body("this is a scam"))
    assert res["results"][0]["action"] == "handoff"
    assert bsp.sent == []


# --- Meta compliance + coexistence -----------------------------------------

async def test_duplicate_delivery_is_noop():
    # Meta retries webhooks; the same message id must NOT trigger a second auto-reply.
    from app.integrations.voice_bridge.idempotency import InMemoryIdempotencyStore
    proc, repo, bsp = _proc(idempotency=InMemoryIdempotencyStore())
    first = await proc.process(_inbound_body("hi", wamid="wamid.dup"))
    second = await proc.process(_inbound_body("hi", wamid="wamid.dup"))
    assert first["results"][0]["action"] == "replied"
    assert second["results"][0]["action"] == "duplicate"
    assert len(bsp.sent) == 1  # replied exactly once despite the redelivery


async def test_coexistence_echo_pauses_ai_and_records_outbound():
    # Business owner replies from the WhatsApp Business app -> record it + AI stands down.
    proc, repo, bsp = _proc()
    res = await proc.process(_echo_body("I've got this one, thanks!"))
    assert res["results"][0]["action"] == "echo_recorded_ai_paused"
    contact = repo.contacts[("org-x", "919812345670")]
    conv = repo.conversations[str(contact.id)]
    assert conv.ai_enabled is False and conv.state == "handoff"
    assert repo.messages[-1]["direction"] == "outbound"
    assert repo.messages[-1]["sent_by"] == "human:whatsapp_app"
    assert bsp.sent == []  # the echo is recorded, never re-sent

    # A following customer message stays SILENT — the human owns the thread now.
    follow = await proc.process(_inbound_body("are you there?", wamid="wamid.after"))
    assert follow["results"][0]["action"] == "ai_paused"
    assert bsp.sent == []


async def test_non_message_field_is_not_auto_replied():
    # history / app-state sync (and any non-'messages' field) must never draw an AI reply.
    proc, repo, bsp = _proc()
    res = await proc.process(_inbound_body("sync noise", field="history"))
    assert res["processed"] == 0 and bsp.sent == []


class _FlakyBSP(MockBSP):
    """Raises on the first free-form send, succeeds afterward — simulates a transient BSP
    failure between reserve and commit."""

    def __init__(self) -> None:
        super().__init__()
        self._failed = False

    async def send_freeform(self, *, to, text, preview_url=False):
        if not self._failed:
            self._failed = True
            raise RuntimeError("transient BSP error")
        return await super().send_freeform(to=to, text=text, preview_url=preview_url)


async def test_reserve_then_commit_redelivers_after_a_failed_send():
    # #1: a failure AFTER reserve must NOT mark the id done — Meta's retry re-drives it
    # (reserve-then-commit), instead of being silently dropped as a duplicate.
    import pytest

    from app.integrations.voice_bridge.idempotency import InMemoryIdempotencyStore
    repo = InMemoryInboundRepo()
    bsp = _FlakyBSP()
    proc = InboundProcessor(repo=repo, bsp=bsp, reply_engine=MockReplyEngine(),
                            org_resolver=lambda pn: "org-x",
                            idempotency=InMemoryIdempotencyStore())
    with pytest.raises(RuntimeError):
        await proc.process(_inbound_body("hi", wamid="wamid.flaky"))
    assert bsp.sent == []                      # first attempt failed to send
    res = await proc.process(_inbound_body("hi", wamid="wamid.flaky"))  # Meta redelivers
    assert res["results"][0]["action"] == "replied" and len(bsp.sent) == 1  # re-driven, not dropped


async def test_idless_echo_is_deduped_by_content():
    # #7: an echo without an id gets a stable synthetic key, so a redelivery is a no-op
    # (no duplicate 'human:whatsapp_app' rows, no re-pause after a hand-back).
    from app.integrations.voice_bridge.idempotency import InMemoryIdempotencyStore
    proc, repo, bsp = _proc(idempotency=InMemoryIdempotencyStore())
    body = {"entry": [{"changes": [{"field": "smb_message_echoes", "value": {
        "metadata": {"phone_number_id": "PN1"},
        "message_echoes": [{"from": "PN1", "to": "919812345670", "type": "text",
                            "text": {"body": "I've got this"}}],  # no id
    }}]}]}
    r1 = await proc.process(body)
    r2 = await proc.process(body)  # Meta redelivers the same id-less echo
    assert r1["results"][0]["action"] == "echo_recorded_ai_paused"
    assert r2["results"][0]["action"] == "duplicate"
    assert sum(1 for m in repo.messages if m["sent_by"] == "human:whatsapp_app") == 1


def test_iter_statuses_is_field_gated():
    # #9: statuses only ride the 'messages' field; a non-'messages' field is ignored.
    from app.schemas.whatsapp import iter_statuses
    non_msg = {"entry": [{"changes": [{"field": "smb_message_echoes", "value": {
        "metadata": {"phone_number_id": "PN1"}, "statuses": [{"id": "x", "status": "read"}]}}]}]}
    assert list(iter_statuses(non_msg)) == []
    msg = {"entry": [{"changes": [{"field": "messages", "value": {
        "statuses": [{"id": "x", "status": "delivered", "recipient_id": "r"}]}}]}]}
    assert len(list(iter_statuses(msg))) == 1


def test_idempotency_reserve_commit_release_semantics():
    from app.integrations.voice_bridge.idempotency import InMemoryIdempotencyStore
    s = InMemoryIdempotencyStore()
    assert s.reserve("a") is True     # newly claimed
    assert s.reserve("a") is False    # in-flight -> duplicate
    s.release("a")                    # failed -> free it
    assert s.reserve("a") is True     # redelivery can re-drive
    s.commit("a")
    assert s.reserve("a") is False    # committed -> duplicate
    assert s.is_duplicate("a") is True


async def _handoff():
    return SimpleNamespace(reply="", handoff=True, reason="escalation")


async def test_inbound_silent_when_ai_disabled_then_human_replies():
    # AI autopilot OFF on the conversation -> inbound recorded, window refreshed,
    # but NO auto-reply is generated or sent (the bot stays silent).
    proc, repo, bsp = _proc()
    await proc.process(_inbound_body("hi"))           # opens the conversation
    contact = repo.contacts[("org-x", "919812345670")]
    conv = repo.conversations[str(contact.id)]
    assert len(bsp.sent) == 1                          # first turn auto-replied
    conv.ai_enabled = False                            # operator toggles AI off

    res = await proc.process(_inbound_body("are you there?"))
    assert res["results"][0]["action"] == "ai_paused"
    assert len(bsp.sent) == 1                          # still silent — no new auto-reply
    assert repo.messages[-1]["direction"] == "inbound"  # inbound still recorded

    # A human reply still goes out through the gate.
    from app.antiban.gate import OutboundRequest, send_outbound
    gate = await send_outbound(OutboundRequest(contact=contact, conversation=conv,
                               intent="operator_reply", text="Hi, a human here."), bsp=bsp)
    assert gate.disposition.value == "sent" and len(bsp.sent) == 2


async def test_status_callback_feeds_quality_watch():
    qrepo = InMemoryQualityRepository()
    number = SimpleNamespace(id="num1", status="active", quality_rating="GREEN", daily_send_cap=1000)
    proc, repo, _ = _proc(quality_repo=qrepo, numbers={"PN1": number})
    repo.add_message(conversation=SimpleNamespace(id="c1"), direction="outbound", text="x",
                     wa_message_id="wamid.9", status="sent")

    r = await proc.handle_status({"id": "wamid.9", "status": "delivered", "phone_number_id": "PN1"})
    assert r["status"] == "delivered"
    assert repo.find_message("wamid.9")["status"] == "delivered"
    assert any(e["event_type"] == "delivered" for e in qrepo.events)


# --- webhook HTTP -----------------------------------------------------------

def _sign(raw: bytes) -> str:
    return "sha256=" + hmac.new(b"wa-test-secret", raw, hashlib.sha256).hexdigest()


def test_webhook_handshake_and_signed_inbound():
    client = TestClient(app)
    r = client.get("/webhooks", params={"hub.mode": "subscribe", "hub.verify_token": "wa-verify",
                                        "hub.challenge": "PING"})
    assert r.status_code == 200 and r.text == "PING"

    raw = json.dumps(_inbound_body("hello")).encode()
    assert client.post("/webhooks", content=raw,
                       headers={"Content-Type": "application/json",
                                "X-Hub-Signature-256": "sha256=bad"}).status_code == 403
    ok = client.post("/webhooks", content=raw,
                     headers={"Content-Type": "application/json", "X-Hub-Signature-256": _sign(raw)})
    assert ok.status_code == 200 and ok.json()["processed"] >= 1
