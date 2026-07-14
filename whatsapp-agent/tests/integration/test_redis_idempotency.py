"""Redis-backed voice-event idempotency against a real Redis (cross-worker dedupe)."""

from __future__ import annotations

import uuid

from app.integrations.voice_bridge.idempotency import RedisIdempotencyStore


def test_redis_idempotency_dedupes_across_calls(redis_client):
    store = RedisIdempotencyStore(redis_client, ttl_seconds=60)
    event_id = f"evt-{uuid.uuid4().hex}"
    assert store.is_duplicate(event_id) is False   # first delivery -> processed
    assert store.is_duplicate(event_id) is True    # redelivery -> no-op


def test_redis_idempotency_independent_events(redis_client):
    store = RedisIdempotencyStore(redis_client, ttl_seconds=60)
    assert store.is_duplicate(f"a-{uuid.uuid4().hex}") is False
    assert store.is_duplicate(f"b-{uuid.uuid4().hex}") is False
