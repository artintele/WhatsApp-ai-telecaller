"""Tests for inbound protection: rate-limit burst, spam, lists, honeypot, middleware."""

from __future__ import annotations

import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.protection import ProtectionConfig, Protector
from app.protection.bot import timestamp_fresh
from app.protection.events import InMemoryProtectionEventSink
from app.protection.lists import AllowBlockList
from app.protection.middleware import ProtectionMiddleware
from app.protection.ratelimit import InMemoryRateLimiter


def _protector(*, ip_limit=5, identifier_limit=3, blocked=(), allowed=(), enabled=True):
    return Protector(
        config=ProtectionConfig(enabled=enabled, ip_limit=ip_limit, ip_window=60,
                                identifier_limit=identifier_limit, identifier_window=60),
        limiter=InMemoryRateLimiter(),
        lists=AllowBlockList(blocked=blocked, allowed=allowed),
        events=InMemoryProtectionEventSink(),
    )


# --- signed-webhook exemption (rate-limit only) -----------------------------

def test_exempt_skips_rate_limit_but_still_enforces_blocklist():
    p = _protector(ip_limit=1, blocked=("9.9.9.9",))
    # A blocklisted IP is still rejected even on the exempt (signed webhook) path.
    d = p.inspect_request(ip="9.9.9.9", path="/webhooks", skip_rate_limit=True)
    assert not d.allowed and d.status == 403
    # A normal IP is NOT throttled on the exempt path (ip_limit=1 would block the 2nd hit).
    for _ in range(4):
        assert p.inspect_request(ip="1.2.3.4", path="/webhooks", skip_rate_limit=True).allowed
    # But a non-exempt path still throttles that same IP after the limit.
    assert p.inspect_request(ip="5.5.5.5", path="/api").allowed
    assert not p.inspect_request(ip="5.5.5.5", path="/api").allowed


def test_exempt_prefix_matching_respects_path_boundary():
    mw = ProtectionMiddleware(lambda *a: None, protector=_protector(),
                              protected_prefixes=("/webhooks", "/api", "/p"),
                              exempt_prefixes=("/webhooks", "/api/webhooks"))
    assert mw._is_exempt("/webhooks") and mw._is_exempt("/webhooks/x")
    assert mw._is_exempt("/api/webhooks/voice")
    # Siblings that merely share the prefix string are NOT exempt.
    assert not mw._is_exempt("/webhooks-admin")
    assert not mw._is_exempt("/api/webhooks-debug")
    assert not mw._is_exempt("/api/leads")


# --- rate limiting ----------------------------------------------------------

def test_ip_burst_is_throttled():
    p = _protector(ip_limit=5)
    for _ in range(5):
        assert p.inspect_request(ip="1.2.3.4").allowed is True
    blocked = p.inspect_request(ip="1.2.3.4")
    assert blocked.allowed is False and blocked.status == 429
    assert any(e.kind == "rate_limited" for e in p.events.events)


def test_legitimate_traffic_passes():
    p = _protector(ip_limit=100)
    assert p.inspect_request(ip="8.8.8.8", path="/api/conversations").allowed is True
    assert p.assess_submission({"message": "Hi, I'd like to book a demo please"}).allowed is True
    assert p.events.events == []  # nothing flagged


def test_per_identifier_rate_limit():
    p = _protector(identifier_limit=3)
    for _ in range(3):
        assert p.check_identifier("wa:9112345").allowed is True
    assert p.check_identifier("wa:9112345").allowed is False


# --- lists ------------------------------------------------------------------

def test_blocklist_rejects():
    p = _protector(blocked={"9.9.9.9"})
    d = p.inspect_request(ip="9.9.9.9")
    assert d.allowed is False and d.status == 403
    assert any(e.kind == "blocklist" for e in p.events.events)


def test_allowlist_bypasses_rate_limit():
    p = _protector(ip_limit=1, allowed={"7.7.7.7"})
    assert p.inspect_request(ip="7.7.7.7").allowed is True
    assert p.inspect_request(ip="7.7.7.7").allowed is True  # would be limited, but allow-listed


# --- spam + bot -------------------------------------------------------------

def test_spam_payload_is_flagged():
    p = _protector()
    d = p.assess_submission({"message": "CLICK HERE TO WIN free money http://a http://b http://c http://d"})
    assert d.allowed is False and d.status == 422
    assert any(e.kind == "spam" for e in p.events.events)


def test_honeypot_trips_bot_defense():
    p = _protector()
    d = p.assess_submission({"message": "hello", "website": "http://spammer.example"})
    assert d.allowed is False and d.status == 403
    assert any(e.kind == "bot" and e.reason == "honeypot" for e in p.events.events)


def test_timestamp_freshness():
    now = time.time()
    assert timestamp_fresh(now, max_skew=300, now=now) is True
    assert timestamp_fresh(now - 1000, max_skew=300, now=now) is False
    assert timestamp_fresh(None, max_skew=300, now=now) is False


# --- middleware integration -------------------------------------------------

def test_redis_rate_limiter_with_fake_client():
    from app.protection.ratelimit import RedisRateLimiter

    class FakeRedis:
        def __init__(self):
            self.store: dict = {}

        def incr(self, key):
            self.store[key] = self.store.get(key, 0) + 1
            return self.store[key]

        def expire(self, key, seconds):
            pass

    rl = RedisRateLimiter(FakeRedis())
    out = [rl.hit("k", limit=2, window=60) for _ in range(3)]
    assert out[0].allowed and out[1].allowed and not out[2].allowed


def test_db_protection_event_sink_writes_row():
    from app.protection.events import DbProtectionEventSink, ProtectionEvent

    class FakeSession:
        def __init__(self):
            self.added: list = []
            self.committed = False
            self.closed = False

        def add(self, obj):
            self.added.append(obj)

        def commit(self):
            self.committed = True

        def close(self):
            self.closed = True

    sess = FakeSession()
    DbProtectionEventSink(lambda: sess).emit(ProtectionEvent(kind="spam", reason="banned", ip="1.1.1.1"))
    assert sess.committed and sess.closed and len(sess.added) == 1
    row = sess.added[0]
    assert row.kind == "spam" and row.reason == "banned" and row.ip == "1.1.1.1"


def test_middleware_throttles_burst_on_public_path():
    p = _protector(ip_limit=3)
    mini = FastAPI()
    mini.add_middleware(ProtectionMiddleware, protector=p, protected_prefixes=("/api",))

    @mini.get("/api/ping")
    def ping():
        return {"ok": True}

    @mini.get("/open")
    def open_route():
        return {"ok": True}

    client = TestClient(mini)
    for _ in range(3):
        assert client.get("/api/ping").status_code == 200
    assert client.get("/api/ping").status_code == 429          # burst throttled
    assert client.get("/open").status_code == 200              # unprotected path unaffected
