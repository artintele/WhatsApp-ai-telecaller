"""Idempotency for webhook processing: a redelivered event must be a no-op.

Two surfaces:
  * ``is_duplicate(id)`` — one-shot check-and-set. Right when "received" == "done"
    (the voice webhook records the event immediately, before anything can fail).
  * ``reserve(id)`` / ``commit(id)`` / ``release(id)`` — reserve-then-commit. Right when
    processing can fail AFTER the check (the WhatsApp inbound path sends a reply): a
    crash between reserve and commit RELEASES the id so Meta's retry re-drives it, instead
    of marking it "seen" up front and silently dropping the message on retry.

MOCK is in-memory; prod swaps in Redis (shared across workers).
"""

from __future__ import annotations

import collections
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class IdempotencyStore(Protocol):
    def is_duplicate(self, event_id: str) -> bool:
        """True if already processed; else record it and return False (atomic)."""
        ...

    def reserve(self, event_id: str) -> bool:
        """Atomically claim ``event_id``. True if newly claimed (proceed); False if it is
        already committed or in-flight (skip as a duplicate)."""
        ...

    def commit(self, event_id: str) -> None:
        """Finalize a reserved id — future reserve()/is_duplicate() see it as done."""
        ...

    def release(self, event_id: str) -> None:
        """Drop an uncommitted reservation so a redelivery can re-drive it."""
        ...


class InMemoryIdempotencyStore:
    """Process-wide, bounded. Deterministic and offline; fine for MOCK/tests."""

    def __init__(self, *, max_size: int = 10_000) -> None:
        self._committed: set[str] = set()
        self._order: collections.deque[str] = collections.deque(maxlen=max_size)  # O(1) evict
        self._reserved: set[str] = set()

    def _remember(self, event_id: str) -> None:
        if event_id in self._committed:
            return
        if self._order.maxlen and len(self._order) == self._order.maxlen:
            self._committed.discard(self._order[0])  # about to be evicted by append
        self._order.append(event_id)
        self._committed.add(event_id)

    def is_duplicate(self, event_id: str) -> bool:
        if event_id in self._committed:
            return True
        self._remember(event_id)
        return False

    def reserve(self, event_id: str) -> bool:
        if event_id in self._committed or event_id in self._reserved:
            return False
        self._reserved.add(event_id)
        return True

    def commit(self, event_id: str) -> None:
        self._reserved.discard(event_id)
        self._remember(event_id)

    def release(self, event_id: str) -> None:
        self._reserved.discard(event_id)


class RedisIdempotencyStore:
    """Prod store, shared across workers. ``is_duplicate`` uses ``SET NX EX``. The
    reserve/commit/release path uses a short-lived reservation lock (auto-expiring so a
    crashed worker frees the id for retry) plus a committed marker.

    ``client`` is a redis-py client; ``ttl_seconds`` bounds how long a committed id is
    remembered (set above the provider's retry window); ``reserve_ttl_seconds`` bounds
    the in-flight lock (set above worst-case processing time)."""

    def __init__(self, client: Any, *, ttl_seconds: int = 86_400,
                 reserve_ttl_seconds: int = 300, prefix: str = "voice:evt:") -> None:
        self._client = client
        self._ttl = ttl_seconds
        self._reserve_ttl = reserve_ttl_seconds
        self._prefix = prefix

    def _done(self, event_id: str) -> str:
        return f"{self._prefix}{event_id}"

    def _lock(self, event_id: str) -> str:
        return f"{self._prefix}rsv:{event_id}"

    def is_duplicate(self, event_id: str) -> bool:
        return not self._client.set(self._done(event_id), "1", nx=True, ex=self._ttl)

    def reserve(self, event_id: str) -> bool:
        if self._client.exists(self._done(event_id)):
            return False
        return bool(self._client.set(self._lock(event_id), "1", nx=True, ex=self._reserve_ttl))

    def commit(self, event_id: str) -> None:
        self._client.set(self._done(event_id), "1", ex=self._ttl)
        self._client.delete(self._lock(event_id))

    def release(self, event_id: str) -> None:
        self._client.delete(self._lock(event_id))
