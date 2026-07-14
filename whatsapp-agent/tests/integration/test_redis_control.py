"""Redis-backed AI-pause control + reserve/commit idempotency against real Redis.

Verifies the prod (cross-worker) implementations: source-aware holders and the
reserve-then-commit lifecycle. Skips locally when Redis isn't reachable.
"""

from __future__ import annotations

import uuid

from app.integrations.voice_bridge.idempotency import RedisIdempotencyStore
from app.services.conversation_control import OPERATOR, WHATSAPP_APP, RedisAiControlStore


def test_redis_control_source_aware(redis_client):
    store = RedisAiControlStore(redis_client, prefix=f"itest:aipause:{uuid.uuid4().hex[:6]}:")
    org, wa = "itest", f"w-{uuid.uuid4().hex[:8]}"
    assert store.is_ai_enabled(org, wa) is True
    store.pause(org, wa, by=WHATSAPP_APP)
    store.pause(org, wa, by=OPERATOR)
    assert store.is_ai_enabled(org, wa) is False
    store.resume(org, wa, by=OPERATOR)              # console hand-back...
    assert store.is_ai_enabled(org, wa) is False    # ...app still owns it
    store.resume(org, wa, by=WHATSAPP_APP)
    assert store.is_ai_enabled(org, wa) is True


def test_redis_idempotency_reserve_commit(redis_client):
    store = RedisIdempotencyStore(redis_client, prefix=f"itest:idem:{uuid.uuid4().hex[:6]}:")
    eid = f"e-{uuid.uuid4().hex}"
    assert store.reserve(eid) is True     # newly claimed
    assert store.reserve(eid) is False    # in-flight lock held
    store.release(eid)
    assert store.reserve(eid) is True     # freed -> re-drivable
    store.commit(eid)
    assert store.reserve(eid) is False    # committed -> duplicate
