"""Protector — orchestrates inbound defense and emits protection_event records.

Three entry points:
  * ``inspect_request`` — used by the middleware (lists + per-IP rate limit; no body).
  * ``check_identifier`` — per-identifier rate limit (e.g. per wa_id / per page).
  * ``assess_submission`` — spam + honeypot on a parsed payload/text (called by handlers).

Allow-list bypasses all checks; block-list and limit breaches short-circuit and are
logged. Thresholds come from ``ProtectionConfig`` (built from settings).

Phase: 5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.protection import bot, events, spam
from app.protection.events import ProtectionEvent
from app.protection.lists import AllowBlockList
from app.protection.ratelimit import RateLimiter


@dataclass(slots=True)
class ProtectionConfig:
    enabled: bool = True
    ip_limit: int = 2000
    ip_window: int = 60
    identifier_limit: int = 60
    identifier_window: int = 60
    spam_max_urls: int = 3
    spam_max_length: int = 4000
    timestamp_max_skew: int = 300
    honeypot_field: str = "website"

    @classmethod
    def from_settings(cls, s: Any) -> "ProtectionConfig":
        return cls(
            enabled=s.protection_enabled,
            ip_limit=s.protection_rl_ip_limit,
            ip_window=s.protection_rl_ip_window_seconds,
            identifier_limit=s.protection_rl_identifier_limit,
            identifier_window=s.protection_rl_identifier_window_seconds,
            spam_max_urls=s.protection_spam_max_urls,
            spam_max_length=s.protection_spam_max_length,
            timestamp_max_skew=s.protection_timestamp_max_skew_seconds,
            honeypot_field=s.protection_honeypot_field,
        )


@dataclass(slots=True)
class Decision:
    allowed: bool
    status: int = 200
    reason: str = "ok"


class Protector:
    def __init__(self, *, config: ProtectionConfig, limiter: RateLimiter,
                 lists: AllowBlockList, events: Any) -> None:
        self.config = config
        self._limiter = limiter
        self._lists = lists
        self.events = events

    def _emit(self, kind: str, reason: str, *, ip=None, identifier=None, path=None, score=1.0) -> None:
        self.events.emit(ProtectionEvent(kind=kind, reason=reason, ip=ip, identifier=identifier,
                                         path=path, score=score))

    def inspect_request(self, *, ip: str | None, path: str | None = None, method: str = "GET",
                        skip_rate_limit: bool = False) -> Decision:
        if not self.config.enabled:
            return Decision(True)
        if self._lists.is_allowed(ip):
            return Decision(True, reason="allowlisted")
        if self._lists.is_blocked(ip):
            self._emit(events.BLOCKLIST, "ip_blocked", ip=ip, path=path)
            return Decision(False, 403, "ip_blocked")
        # Signature-verified webhooks skip per-IP limiting (Meta's shared egress IPs would
        # be throttled), but still honor the block/allow lists checked above.
        if skip_rate_limit:
            return Decision(True)
        res = self._limiter.hit(f"ip:{ip}", limit=self.config.ip_limit, window=self.config.ip_window)
        if not res.allowed:
            self._emit(events.RATE_LIMITED, "ip_rate_limited", ip=ip, path=path)
            return Decision(False, 429, "ip_rate_limited")
        return Decision(True)

    def check_identifier(self, identifier: str, *, ip=None, path=None) -> Decision:
        if not self.config.enabled or self._lists.is_allowed(ip):
            return Decision(True)
        res = self._limiter.hit(f"id:{identifier}", limit=self.config.identifier_limit,
                                window=self.config.identifier_window)
        if not res.allowed:
            self._emit(events.RATE_LIMITED, "identifier_rate_limited", ip=ip, identifier=identifier, path=path)
            return Decision(False, 429, "identifier_rate_limited")
        return Decision(True)

    def assess_submission(self, payload: Any, *, ip=None, identifier=None, path=None) -> Decision:
        """Spam + honeypot on a parsed submission. Allow-list bypasses."""
        if not self.config.enabled or self._lists.is_allowed(ip):
            return Decision(True)
        if bot.honeypot_tripped(payload, self.config.honeypot_field):
            self._emit(events.BOT, "honeypot", ip=ip, identifier=identifier, path=path)
            return Decision(False, 403, "honeypot")
        verdict = spam.assess_text(
            spam.extract_text(payload), max_urls=self.config.spam_max_urls,
            max_length=self.config.spam_max_length,
        )
        if verdict.is_spam:
            self._emit(events.SPAM, ",".join(verdict.reasons), ip=ip, identifier=identifier,
                       path=path, score=verdict.score)
            return Decision(False, 422, "spam")
        return Decision(True)
