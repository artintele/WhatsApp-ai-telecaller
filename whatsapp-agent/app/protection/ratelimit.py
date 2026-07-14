"""Rate limiters: per-IP and per-identifier fixed-window counters.

``RedisRateLimiter`` is the production backend (atomic INCR + EXPIRE);
``InMemoryRateLimiter`` is the offline/dev/test fallback. Both share the
``RateLimiter`` Protocol so the protector is backend-agnostic.

Phase: 5.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable


@dataclass(slots=True)
class RateResult:
    allowed: bool
    remaining: int
    retry_after: int


@runtime_checkable
class RateLimiter(Protocol):
    def hit(self, key: str, *, limit: int, window: int) -> RateResult: ...


class InMemoryRateLimiter:
    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._counts: dict[tuple[str, int], int] = {}
        self._clock = clock or time.time

    def hit(self, key: str, *, limit: int, window: int) -> RateResult:
        now = int(self._clock())
        bucket = now // window
        k = (key, bucket)
        self._counts[k] = self._counts.get(k, 0) + 1
        used = self._counts[k]
        allowed = used <= limit
        retry = 0 if allowed else window - (now % window)
        return RateResult(allowed, max(0, limit - used), retry)


class RedisRateLimiter:
    """Production limiter: INCR the window key, set TTL on first hit."""

    def __init__(self, redis_client: Any) -> None:
        self._redis = redis_client

    def hit(self, key: str, *, limit: int, window: int) -> RateResult:
        now = int(time.time())
        bucket = now // window
        redis_key = f"rl:{key}:{bucket}"
        used = self._redis.incr(redis_key)
        if used == 1:
            self._redis.expire(redis_key, window)
        allowed = used <= limit
        retry = 0 if allowed else window - (now % window)
        return RateResult(allowed, max(0, limit - used), retry)
