"""Voice bridge — the single coupling point to the separate AI voice-agent repo.

WhatsApp agent  --(VoiceAgent client: place_call / request_callback)-->  Voice repo
WhatsApp agent  <--(signed webhook: call.completed / callback_requested)-- Voice repo

Neither repo imports the other's internals; the event contract (see
docs/VOICE_BRIDGE_CONTRACT.md) is the shared truth. MOCK-first: MockVoiceAgent
simulates the voice repo so we build and test before it's connected.
"""

from app.integrations.voice_bridge.client import (
    CallbackRequest,
    CallRequest,
    HttpVoiceAgent,
    MockVoiceAgent,
    VoiceAgent,
)
from app.integrations.voice_bridge.events import (
    ALLOWED_EVENT_TYPES,
    VoiceEvent,
    parse_event,
)
from app.integrations.voice_bridge.idempotency import (
    IdempotencyStore,
    InMemoryIdempotencyStore,
)

__all__ = [
    "ALLOWED_EVENT_TYPES",
    "CallRequest",
    "CallbackRequest",
    "HttpVoiceAgent",
    "IdempotencyStore",
    "InMemoryIdempotencyStore",
    "MockVoiceAgent",
    "VoiceAgent",
    "VoiceEvent",
    "parse_event",
]
