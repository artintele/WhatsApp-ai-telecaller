"""Channel-adaptive orchestration (Wedge B).

One brain — consent + reputation + window + emotion — picking WhatsApp / SMS / voice
per moment, with graceful fallback when a number is cooling.
"""

from __future__ import annotations

from app.channels.adapters import (
    MockSmsTransport,
    MockVoiceTransport,
    SmsAdapter,
    SmsTransport,
    VoiceAdapter,
    VoiceTransport,
    WhatsAppAdapter,
)
from app.channels.base import (
    Channel,
    ChannelAdapter,
    ChannelCapability,
    DeliveryRequest,
    DeliveryResult,
)
from app.channels.orchestrator import ChannelOrchestrator, OrchestrationResult
from app.channels.policy import (
    ChannelContext,
    ChannelDecision,
    ChannelSelectionPolicy,
    RankedChannel,
)

__all__ = [
    "Channel",
    "ChannelAdapter",
    "ChannelCapability",
    "DeliveryRequest",
    "DeliveryResult",
    "WhatsAppAdapter",
    "SmsAdapter",
    "SmsTransport",
    "MockSmsTransport",
    "VoiceAdapter",
    "VoiceTransport",
    "MockVoiceTransport",
    "ChannelContext",
    "ChannelDecision",
    "ChannelSelectionPolicy",
    "RankedChannel",
    "ChannelOrchestrator",
    "OrchestrationResult",
]
