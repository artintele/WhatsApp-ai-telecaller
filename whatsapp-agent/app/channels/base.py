"""Channel abstraction — the transport-agnostic surface the orchestrator delivers through.

A *channel* is HOW a message reaches a contact right now: WhatsApp, SMS, or a voice
call. Each has different capabilities (rich media, the WhatsApp 24h-window rule,
intrusiveness, relative cost) and wraps a different transport. The channel-selection
policy (see ``policy.py``) reads consent + reputation + window + emotion and picks one
channel per moment; the adapters here only know how to *deliver* on their transport.

This is Wedge B: one brain, many channels. The same consent/reputation/window/emotion
signals that drive the WhatsApp anti-ban gate also drive cross-channel orchestration,
so a cooling WhatsApp number falls back to SMS or a voice call instead of going silent.

Numbers stay dedicated to one org (no shared warm pool) — adapters are constructed
per-org by the caller; nothing here pools transports across tenants.

Phase: 5 (Stage 2 — Wedge B).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, runtime_checkable


class Channel(str, Enum):
    """A delivery channel. Ordered roughly by default preference / cost."""

    WHATSAPP = "whatsapp"
    SMS = "sms"
    VOICE = "voice"


@dataclass(frozen=True, slots=True)
class ChannelCapability:
    """Static description of what a channel can carry and what it costs us.

    ``relative_cost`` and ``intrusiveness`` are unitless weights (1 = cheap/gentle)
    the selection policy uses to break ties and to reserve voice for moments that
    justify it. ``requires_open_window`` is the WhatsApp 24h free-form rule.
    """

    channel: Channel
    rich_media: bool
    supports_freeform: bool
    supports_template: bool
    requires_open_window: bool
    intrusiveness: int  # 1 (passive) .. 5 (a ringing phone)
    relative_cost: float


@dataclass(slots=True)
class DeliveryRequest:
    """What to deliver, plus the context an adapter may need.

    ``contact``/``conversation`` are the ORM rows (Any to stay import-light and
    testable with fakes); the WhatsApp adapter routes them through the anti-ban
    gate, while SMS/voice adapters only need ``to`` + ``text``.

    ``disclose_ai`` defaults True — disclosed-AI is a product feature, not a
    weakness; adapters that synthesize speech/text prepend a disclosure.
    """

    to: str
    text: str | None = None
    intent: str = "reply"
    template_name: str | None = None
    template_language: str | None = None
    components: list[dict] | None = None
    contact: Any = None
    conversation: Any = None
    disclose_ai: bool = True
    now: Any = None


@dataclass(slots=True)
class DeliveryResult:
    """Outcome of a single channel delivery attempt."""

    channel: Channel
    provider: str
    status: str  # sent | queued | suppressed | failed
    message_id: str | None = None
    detail: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in ("sent", "queued")


@runtime_checkable
class ChannelAdapter(Protocol):
    """Contract every channel adapter implements. Delivery is async (network I/O)."""

    @property
    def channel(self) -> Channel: ...

    @property
    def capability(self) -> ChannelCapability: ...

    async def deliver(self, req: DeliveryRequest) -> DeliveryResult: ...


def disclosure_prefix(org_name: str | None = None) -> str:
    """Standard disclosed-AI preamble for synthesized SMS/voice content."""
    who = org_name or "the team"
    return f"This is an AI assistant from {who}. "
