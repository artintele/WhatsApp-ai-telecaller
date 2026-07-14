"""24h session-window tracking + outbound send-mode decision.

Two responsibilities for Phase 1 (RAG/human-handoff routing comes later):

* ``register_inbound`` — an inbound message refreshes the conversation's
  ``window_expires_at`` to inbound + 24h and reopens a closed thread.
* ``plan_outbound`` — for an outbound intent, decide whether a free-form message
  is allowed (window open) or an approved template is required (window closed).

Window-only logic. Consent/contactability (see ``services.consent``) and pacing/
quality (see ``app.antiban``) are separate gate stages layered on top of this.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from app.utils.time_windows import is_window_open, utcnow, window_expiry


class SendMode(str, Enum):
    FREEFORM = "freeform"  # inside the 24h window: any message allowed
    TEMPLATE = "template"  # outside the window: pre-approved template required


@dataclass(slots=True)
class OutboundPlan:
    mode: SendMode
    window_open: bool
    reason: str

    @property
    def allows_freeform(self) -> bool:
        return self.mode is SendMode.FREEFORM

    @property
    def requires_template(self) -> bool:
        return self.mode is SendMode.TEMPLATE


def register_inbound(
    conversation: Any,
    *,
    message_at: datetime | None = None,
    now: datetime | None = None,
) -> Any:
    """Refresh the 24h window from an inbound message and reopen if closed."""
    at = message_at or now or utcnow()
    conversation.last_inbound_at = at
    conversation.window_expires_at = window_expiry(at)
    if getattr(conversation, "state", None) == "closed":
        conversation.state = "open"
    return conversation


def plan_outbound(conversation: Any, *, now: datetime | None = None) -> OutboundPlan:
    """Decide the send mode for an outbound intent based on the 24h window."""
    now = now or utcnow()
    if is_window_open(getattr(conversation, "window_expires_at", None), now):
        return OutboundPlan(SendMode.FREEFORM, True, "within 24h customer-service window")
    return OutboundPlan(SendMode.TEMPLATE, False, "outside 24h window; approved template required")
