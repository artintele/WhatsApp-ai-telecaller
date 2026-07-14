"""Consent store: opt-in/opt-out ledger, instant STOP/unsubscribe, contactability.

Every consent change appends an immutable row to ``consent_events`` (the legal
source of truth under DPDP) AND updates the denormalized cache on ``contacts``
(``is_opted_in`` / ``opted_in_at`` / ``is_unsubscribed``) so the anti-ban gate can
check contactability with a single read.

STOP/unsubscribe is honored **instantly**: the cache flips to suppressed in the
same call that records the event, so ``is_contactable`` returns False immediately —
before any flush latency matters.

Functions take a SQLAlchemy ``Session`` (anything exposing ``.add()``) and an ORM
``Contact``; ``occurred_at`` is injectable for determinism. No network, no LLM.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from app.db.models.consent_event import ConsentEvent
from app.utils.time_windows import utcnow

# Inbound texts that mean "stop messaging me", across the WhatsApp standard set
# plus a few Hindi/Hinglish variants for the Indic verticals.
STOP_KEYWORDS = frozenset(
    {
        "stop",
        "stopall",
        "unsubscribe",
        "cancel",
        "end",
        "quit",
        "optout",
        "opt-out",
        "opt out",
        "band karo",
        "bandh karo",
        "रोको",
        "बंद",
        "बंद करो",
    }
)


class _Adder(Protocol):
    def add(self, instance: Any) -> None: ...


def is_stop_keyword(text: str | None) -> bool:
    """True iff the inbound text is an opt-out keyword (case/space-insensitive)."""
    if not text:
        return False
    return text.strip().lower() in STOP_KEYWORDS


def is_contactable(contact: Any) -> bool:
    """May we send to this contact at all? Opted in and not unsubscribed.

    Pure read of the contact's cached consent state — the gate's first check.
    """
    return bool(getattr(contact, "is_opted_in", False)) and not bool(
        getattr(contact, "is_unsubscribed", False)
    )


def _append_event(
    session: _Adder,
    contact: Any,
    event_type: str,
    source: str,
    *,
    legal_basis: str | None = None,
    source_text: str | None = None,
    context: dict | None = None,
    occurred_at: datetime | None = None,
) -> ConsentEvent:
    event = ConsentEvent(
        contact_id=contact.id,
        event_type=event_type,
        source=source,
        legal_basis=legal_basis,
        source_text=source_text,
        context=context or {},
        occurred_at=occurred_at or utcnow(),
    )
    session.add(event)
    return event


def opt_in(
    session: _Adder,
    contact: Any,
    *,
    source: str,
    legal_basis: str = "explicit_consent",
    source_text: str | None = None,
    context: dict | None = None,
    occurred_at: datetime | None = None,
) -> ConsentEvent:
    """Record an opt-in and mark the contact contactable."""
    at = occurred_at or utcnow()
    contact.is_opted_in = True
    contact.opted_in_at = at
    contact.is_unsubscribed = False
    return _append_event(
        session, contact, "opt_in", source,
        legal_basis=legal_basis, source_text=source_text, context=context, occurred_at=at,
    )


def opt_out(
    session: _Adder,
    contact: Any,
    *,
    source: str,
    source_text: str | None = None,
    occurred_at: datetime | None = None,
) -> ConsentEvent:
    """Record a voluntary opt-out and suppress the contact."""
    contact.is_opted_in = False
    contact.is_unsubscribed = True
    return _append_event(
        session, contact, "opt_out", source, source_text=source_text, occurred_at=occurred_at
    )


def handle_stop(
    session: _Adder,
    contact: Any,
    *,
    source: str = "whatsapp_inbound",
    source_text: str | None = None,
    occurred_at: datetime | None = None,
) -> ConsentEvent:
    """Honor an inbound STOP **instantly**: suppress now, record a 'stop' event."""
    contact.is_opted_in = False
    contact.is_unsubscribed = True
    return _append_event(
        session, contact, "stop", source, source_text=source_text, occurred_at=occurred_at
    )


def resubscribe(
    session: _Adder,
    contact: Any,
    *,
    source: str,
    source_text: str | None = None,
    occurred_at: datetime | None = None,
) -> ConsentEvent:
    """Re-enable a previously suppressed contact (explicit opt back in)."""
    at = occurred_at or utcnow()
    contact.is_opted_in = True
    contact.opted_in_at = at
    contact.is_unsubscribed = False
    return _append_event(
        session, contact, "resubscribe", source, source_text=source_text, occurred_at=at
    )


def dnd_scrub(
    session: _Adder,
    contact: Any,
    *,
    source: str = "dnd_registry",
    source_text: str | None = None,
    occurred_at: datetime | None = None,
) -> ConsentEvent:
    """Suppress a contact found on a Do-Not-Disturb registry."""
    contact.is_opted_in = False
    contact.is_unsubscribed = True
    return _append_event(
        session, contact, "dnd_scrub", source, source_text=source_text, occurred_at=occurred_at
    )
