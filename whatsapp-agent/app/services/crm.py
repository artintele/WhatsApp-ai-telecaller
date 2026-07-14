"""Shared customer record (reused from the voice agent).

Phase 2 uses this to write emotion/intent signals back to the contact's CRM record
and to read account value for escalation. The CRM itself is behind a Protocol so
production points at the real shared store and tests use an in-memory double.

Phase: 1/2.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class CRMClient(Protocol):
    def record_intent(
        self, contact_id: Any, *, emotion: str, intent: str, escalate: bool, note: str | None = None
    ) -> None: ...

    def record_sales_inquiry(
        self, contact_id: Any, *, org_id: str, product_id: Any, intent_score: float,
        language: str | None = None, conversation_id: Any = None,
    ) -> None: ...


class InMemoryCRM:
    """Test/dev CRM: keeps a per-contact list of recorded signals + sales inquiries."""

    def __init__(self) -> None:
        self.records: dict[str, list[dict]] = {}
        self.sales_inquiries: list[dict] = []

    def record_intent(self, contact_id, *, emotion, intent, escalate, note=None) -> None:
        self.records.setdefault(str(contact_id), []).append(
            {"emotion": emotion, "intent": intent, "escalate": escalate, "note": note}
        )

    def record_sales_inquiry(self, contact_id, *, org_id, product_id, intent_score,
                             language=None, conversation_id=None) -> None:
        self.sales_inquiries.append({
            "contact_id": str(contact_id), "org_id": org_id,
            "product_id": str(product_id) if product_id else None,
            "intent_score": intent_score, "language": language,
            "conversation_id": str(conversation_id) if conversation_id else None,
        })


def is_high_value(contact: Any) -> bool:
    """High-value accounts (escalate to a human regardless of emotion)."""
    attrs = getattr(contact, "attributes", None) or {}
    return bool(attrs.get("high_value")) or attrs.get("tier") in {"vip", "priority"}


def log_emotion_intent(crm: CRMClient, contact: Any, classification: Any) -> None:
    """Write the detected emotion/intent to the CRM record and cache it on the contact."""
    emotion = getattr(classification.emotion, "value", str(classification.emotion))
    crm.record_intent(
        getattr(contact, "id", None),
        emotion=emotion,
        intent=classification.intent,
        escalate=classification.escalate,
    )
    attrs = dict(getattr(contact, "attributes", None) or {})
    attrs["last_emotion"] = emotion
    attrs["last_intent"] = classification.intent
    contact.attributes = attrs
