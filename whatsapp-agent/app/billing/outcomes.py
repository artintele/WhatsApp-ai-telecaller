"""Outcome attribution: record billable outcomes from domain signals.

``OutcomeRecorder`` writes org-scoped, append-only, idempotent outcome records.
``OutcomeEventHandler`` is an EventSink adapter that maps domain events
(``lead.intent`` → qualified_lead, ``lead.converted`` → conversion, …) to outcomes,
so it composes with the existing event fan-out. Repos sit behind a Protocol
(in-memory for tests, DB-backed for prod).

Phase: 5 (Stage 1).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.utils.time_windows import utcnow

# Outcome types (mirror app/db/models/outcome_event.py).
BOOKED_DEMO = "booked_demo"
QUALIFIED_LEAD = "qualified_lead"
RECOVERED_PAYMENT = "recovered_payment"
CONVERSION = "conversion"

# Default event -> (outcome type, source) mapping.
DEFAULT_EVENT_MAP = {
    "lead.intent": (QUALIFIED_LEAD, "sales"),
    "lead.converted": (CONVERSION, "sales"),
    "demo.booked": (BOOKED_DEMO, "scheduling"),
    "payment.recovered": (RECOVERED_PAYMENT, "sequencer"),
}


@dataclass(slots=True)
class Outcome:
    id: str
    org_id: str
    type: str
    source: str
    contact_id: str | None = None
    conversation_id: str | None = None
    amount: Any = None
    currency: str | None = None
    idempotency_key: str | None = None
    occurred_at: datetime | None = None
    detail: dict = field(default_factory=dict)


@runtime_checkable
class OutcomeRepository(Protocol):
    def exists(self, idempotency_key: str) -> bool: ...
    def add(self, outcome: Outcome) -> Outcome: ...
    def list(self, org_id: str) -> list[Outcome]: ...


class InMemoryOutcomeRepository:
    def __init__(self) -> None:
        self._rows: list[Outcome] = []
        self._keys: set[str] = set()

    def exists(self, idempotency_key: str) -> bool:
        return bool(idempotency_key) and idempotency_key in self._keys

    def add(self, outcome: Outcome) -> Outcome:
        self._rows.append(outcome)
        if outcome.idempotency_key:
            self._keys.add(outcome.idempotency_key)
        return outcome

    def list(self, org_id: str) -> list[Outcome]:
        return [o for o in self._rows if o.org_id == org_id]


class DbOutcomeRepository:
    """Production repo over outcome_events (session-backed)."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    def exists(self, idempotency_key: str) -> bool:
        from sqlalchemy import select

        from app.db.models.outcome_event import OutcomeEvent

        session = self._session_factory()
        try:
            return session.execute(
                select(OutcomeEvent.id).where(OutcomeEvent.idempotency_key == idempotency_key)
            ).first() is not None
        finally:
            session.close()

    def add(self, outcome: Outcome) -> Outcome:
        from app.db.models.outcome_event import OutcomeEvent

        session = self._session_factory()
        try:
            session.add(OutcomeEvent(
                org_id=outcome.org_id, contact_id=outcome.contact_id,
                conversation_id=outcome.conversation_id, type=outcome.type, amount=outcome.amount,
                currency=outcome.currency, source=outcome.source,
                idempotency_key=outcome.idempotency_key, detail=outcome.detail,
            ))
            session.commit()
        finally:
            session.close()
        return outcome

    def list(self, org_id: str) -> list[Outcome]:
        from sqlalchemy import select

        from app.db.models.outcome_event import OutcomeEvent

        session = self._session_factory()
        try:
            rows = session.execute(
                select(OutcomeEvent).where(OutcomeEvent.org_id == org_id)
            ).scalars().all()
            return [Outcome(id=str(r.id), org_id=r.org_id, type=r.type, source=r.source,
                            contact_id=str(r.contact_id) if r.contact_id else None,
                            amount=r.amount, currency=r.currency,
                            idempotency_key=r.idempotency_key, occurred_at=r.occurred_at,
                            detail=dict(r.detail or {})) for r in rows]
        finally:
            session.close()


class OutcomeRecorder:
    def __init__(self, *, repo: OutcomeRepository) -> None:
        self._repo = repo

    def record(self, *, org_id: str, type: str, source: str, contact_id: str | None = None,
               conversation_id: str | None = None, amount: Any = None, currency: str | None = None,
               idempotency_key: str | None = None, detail: dict | None = None) -> Outcome | None:
        if not org_id:
            raise ValueError("org_id is required to record an outcome")
        if idempotency_key and self._repo.exists(idempotency_key):
            return None  # idempotent: already recorded
        return self._repo.add(Outcome(
            id=str(uuid.uuid4()), org_id=org_id, type=type, source=source, contact_id=contact_id,
            conversation_id=conversation_id, amount=amount, currency=currency,
            idempotency_key=idempotency_key, occurred_at=utcnow(), detail=detail or {},
        ))

    def outcomes(self, org_id: str) -> list[Outcome]:
        return self._repo.list(org_id)


class OutcomeEventHandler:
    """EventSink adapter mapping domain events to recorded outcomes."""

    def __init__(self, recorder: OutcomeRecorder, *, event_map: dict | None = None) -> None:
        self._recorder = recorder
        self._map = event_map or DEFAULT_EVENT_MAP

    def emit(self, event_type: str, payload: dict) -> None:
        mapping = self._map.get(event_type)
        if mapping is None or not payload.get("org_id"):
            return
        outcome_type, source = mapping
        contact_id = payload.get("contact_id")
        self._recorder.record(
            org_id=payload["org_id"], type=outcome_type, source=source, contact_id=contact_id,
            conversation_id=payload.get("conversation_id"), amount=payload.get("amount"),
            currency=payload.get("currency"),
            idempotency_key=f"{event_type}:{contact_id}:{payload.get('product_id') or ''}",
            detail={k: payload[k] for k in ("product_id", "intent_score") if k in payload},
        )
