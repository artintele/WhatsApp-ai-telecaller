"""AI-autopilot control — the single source of truth for "is the AI paused for
(org, customer)?", shared across the operator console and the live inbound path.

Design (addresses the code-review cluster):
  * **Single source of truth** — the inbound reply gate and the console summary both
    read this store; conversation state fields are mirrors, not independent truth.
  * **Source-aware holders** — several holders (operator / whatsapp_app / voice /
    escalation) can pause the same conversation; the AI resumes only when the relevant
    holder releases. A console "AI on" (resume by=operator) cannot silently un-pause a
    takeover a human still owns from the WhatsApp Business app.
  * **TTL holders** — a business-app takeover carries a TTL so the AI is not silenced
    *forever* if the owner never formally hands back.
  * **Protocol + impls** — prod uses Redis (shared across workers, so a pause on one
    worker is honored by all); MOCK/dev is in-memory and bounded.
"""

from __future__ import annotations

import time
from typing import Protocol, runtime_checkable

# Well-known pause holders.
OPERATOR = "operator"
WHATSAPP_APP = "whatsapp_app"
VOICE = "voice"
ESCALATION = "escalation"


def _now() -> float:
    return time.time()


@runtime_checkable
class AiControlStore(Protocol):
    def is_ai_enabled(self, org_id: str, wa_id: str | None) -> bool: ...
    def pause(self, org_id: str, wa_id: str | None, *, by: str = OPERATOR,
              ttl_seconds: int | None = None) -> None: ...
    def resume(self, org_id: str, wa_id: str | None, *, by: str | None = None) -> None: ...
    def holders(self, org_id: str, wa_id: str | None) -> set[str]: ...


class InMemoryAiControlStore:
    """Process-local, source-aware, TTL-aware, bounded. Fine for dev/tests/single worker."""

    def __init__(self, *, max_keys: int = 50_000) -> None:
        # (org_id, wa_id) -> {holder: expiry_epoch | None}
        self._holders: dict[tuple[str, str], dict[str, float | None]] = {}
        self._max = max_keys

    def _live(self, key: tuple[str, str]) -> dict[str, float | None]:
        holders = self._holders.get(key)
        if not holders:
            return {}
        now = _now()
        for h in [h for h, exp in holders.items() if exp is not None and exp <= now]:
            del holders[h]
        if not holders:
            self._holders.pop(key, None)
            return {}
        return holders

    def is_ai_enabled(self, org_id: str, wa_id: str | None) -> bool:
        return True if not wa_id else not self._live((org_id, wa_id))

    def pause(self, org_id: str, wa_id: str | None, *, by: str = OPERATOR,
              ttl_seconds: int | None = None) -> None:
        if not wa_id:
            return
        holders = self._holders.setdefault((org_id, wa_id), {})
        holders[by] = (_now() + ttl_seconds) if ttl_seconds else None
        if len(self._holders) > self._max:  # crude bound; pauses are few in practice
            self._holders.pop(next(iter(self._holders)), None)

    def resume(self, org_id: str, wa_id: str | None, *, by: str | None = None) -> None:
        if not wa_id:
            return
        key = (org_id, wa_id)
        if by is None:
            self._holders.pop(key, None)
            return
        holders = self._holders.get(key)
        if holders:
            holders.pop(by, None)
            if not holders:
                self._holders.pop(key, None)

    def holders(self, org_id: str, wa_id: str | None) -> set[str]:
        return set(self._live((org_id, wa_id))) if wa_id else set()


class RedisAiControlStore:
    """Redis-backed and shared across workers. One hash per (org, wa): field=holder,
    value=expiry epoch (0 = never). A pause on any worker is seen by every worker."""

    def __init__(self, client, *, prefix: str = "aipause:") -> None:
        self._c = client
        self._prefix = prefix

    def _key(self, org_id: str, wa_id: str) -> str:
        return f"{self._prefix}{org_id}:{wa_id}"

    def _live(self, key: str) -> set[str]:
        raw = self._c.hgetall(key)
        if not raw:
            return set()
        now = _now()
        live: set[str] = set()
        expired: list[str] = []
        for h, exp in raw.items():
            holder = h.decode() if isinstance(h, bytes) else h
            expiry = float(exp)
            (expired.append(holder) if expiry and expiry <= now else live.add(holder))
        if expired:
            self._c.hdel(key, *expired)
        if not live:
            self._c.delete(key)
        return live

    def is_ai_enabled(self, org_id: str, wa_id: str | None) -> bool:
        return True if not wa_id else not self._live(self._key(org_id, wa_id))

    def pause(self, org_id: str, wa_id: str | None, *, by: str = OPERATOR,
              ttl_seconds: int | None = None) -> None:
        if not wa_id:
            return
        key = self._key(org_id, wa_id)
        self._c.hset(key, by, (_now() + ttl_seconds) if ttl_seconds else 0)
        if ttl_seconds:  # keep the hash alive at least until the holder expires
            self._c.expire(key, ttl_seconds)

    def resume(self, org_id: str, wa_id: str | None, *, by: str | None = None) -> None:
        if not wa_id:
            return
        key = self._key(org_id, wa_id)
        self._c.delete(key) if by is None else self._c.hdel(key, by)

    def holders(self, org_id: str, wa_id: str | None) -> set[str]:
        return self._live(self._key(org_id, wa_id)) if wa_id else set()


# Backward-compatible alias — the default (in-memory) implementation.
ConversationControl = InMemoryAiControlStore
