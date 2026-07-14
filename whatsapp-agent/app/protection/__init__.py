"""Cross-cutting inbound protection (distinct from the outbound anti-ban gate)."""

from __future__ import annotations

from app.protection.engine import Decision, ProtectionConfig, Protector
from app.protection.middleware import ProtectionMiddleware

__all__ = ["Decision", "ProtectionConfig", "Protector", "ProtectionMiddleware",
           "get_protector", "PROTECTED_PREFIXES", "WEBHOOK_EXEMPT_PREFIXES"]

# Public path prefixes the middleware guards (Meta + WhatsApp webhooks, operator API,
# and the org display page once it exists).
PROTECTED_PREFIXES = ("/webhooks", "/api", "/p")

# Signature-verified webhook endpoints exempt from per-IP rate limiting (see
# ProtectionMiddleware.dispatch). Covers WhatsApp (/webhooks), Meta Lead Ads
# (/webhooks/meta/leads), and the voice bridge (/api/webhooks/voice).
WEBHOOK_EXEMPT_PREFIXES = ("/webhooks", "/api/webhooks")

_protector: Protector | None = None


def get_protector() -> Protector:
    """Process-wide protector built from settings (Redis limiter in prod)."""
    global _protector
    if _protector is None:
        from app.core.config import get_settings
        from app.protection.events import DbProtectionEventSink, InMemoryProtectionEventSink
        from app.protection.lists import AllowBlockList, parse_csv
        from app.protection.ratelimit import InMemoryRateLimiter, RedisRateLimiter

        s = get_settings()
        if s.protection_use_redis:
            import redis  # type: ignore

            limiter = RedisRateLimiter(redis.from_url(s.redis_url))
        else:
            limiter = InMemoryRateLimiter()
        if s.protection_persist_events:
            from app.db.session import session_factory

            events = DbProtectionEventSink(session_factory())
        else:
            events = InMemoryProtectionEventSink()
        _protector = Protector(
            config=ProtectionConfig.from_settings(s),
            limiter=limiter,
            lists=AllowBlockList(blocked=parse_csv(s.protection_blocklist_ips),
                                 allowed=parse_csv(s.protection_allowlist_ips)),
            events=events,
        )
        # In MOCK mode, seed representative threat events so the Protection screen
        # demonstrates monitoring (prod starts empty and fills live).
        if s.bsp_provider == "mock" and isinstance(events, InMemoryProtectionEventSink):
            from app.protection.events import ProtectionEvent

            for ev in (
                ProtectionEvent(kind="rate_limited", reason="too many requests", ip="103.21.44.12",
                                path="/webhooks", score=1.0),
                ProtectionEvent(kind="spam", reason="excessive URLs in message", ip="45.12.9.7",
                                path="/api", score=0.8),
                ProtectionEvent(kind="bot", reason="automated signature", ip="198.51.100.23",
                                path="/webhooks", score=0.9),
            ):
                events.emit(ev)
    return _protector
