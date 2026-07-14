"""Inbound voice event envelope (Voice -> WA). Parse + validate the documented
contract (docs/VOICE_BRIDGE_CONTRACT.md) before anything touches our data."""

from __future__ import annotations

from dataclasses import dataclass

# Event types the webhook accepts. ``call.completed`` carries a finished call;
# ``callback_requested`` is the voice side asking us to follow up (e.g. on WhatsApp).
ALLOWED_EVENT_TYPES = ("call.completed", "callback_requested")
CONTRACT_VERSION = "1.0"

_REQUIRED = ("event_id", "event_type", "occurred_at", "org_id", "version", "data")


@dataclass(slots=True)
class VoiceEvent:
    event_id: str
    event_type: str
    occurred_at: str
    org_id: str
    version: str
    data: dict


def parse_event(body: dict) -> VoiceEvent:
    """Validate the envelope. Raises ``ValueError`` (-> 400) on anything malformed."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    missing = [k for k in _REQUIRED if k not in body]
    if missing:
        raise ValueError(f"missing field(s): {', '.join(missing)}")
    if body["event_type"] not in ALLOWED_EVENT_TYPES:
        raise ValueError(f"event_type must be one of {ALLOWED_EVENT_TYPES}")
    if not isinstance(body["data"], dict):
        raise ValueError("data must be an object")
    if not str(body.get("event_id") or "").strip():
        raise ValueError("event_id is required")
    if not str(body.get("org_id") or "").strip():
        raise ValueError("org_id is required")
    return VoiceEvent(
        event_id=str(body["event_id"]),
        event_type=str(body["event_type"]),
        occurred_at=str(body["occurred_at"]),
        org_id=str(body["org_id"]),
        version=str(body["version"]),
        data=body["data"],
    )
