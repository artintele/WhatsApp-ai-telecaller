"""Deliverability SLA reporter (Wedge A: sell deliverability/outcomes).

Computes per-number quality, delivery/read/answer rates, and block/report rates
from the quality tables, org-scoped. The data source is a Protocol so production
reads numbers + quality_events/messages while tests use an in-memory double.

Phase: 5 (Stage 1).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.utils.time_windows import utcnow


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


@dataclass(slots=True)
class NumberSLA:
    number_id: str
    label: str | None
    quality_rating: str
    tier: str | None
    status: str
    sent: int
    delivered: int
    read: int
    answered: int
    blocked: int
    reported: int
    failed: int

    @property
    def delivery_rate(self) -> float:
        return _rate(self.delivered, self.sent)

    @property
    def read_rate(self) -> float:
        return _rate(self.read, self.delivered)

    @property
    def answer_rate(self) -> float:
        return _rate(self.answered, self.delivered)

    @property
    def block_rate(self) -> float:
        return _rate(self.blocked, self.sent)

    @property
    def report_rate(self) -> float:
        return _rate(self.reported, self.sent)


@runtime_checkable
class DeliverabilitySource(Protocol):
    def numbers(self, org_id: str) -> list[dict]: ...
    def counts(self, number_id: str) -> dict: ...


class InMemoryDeliverabilitySource:
    def __init__(self) -> None:
        self._numbers: dict[str, list[dict]] = {}
        self._counts: dict[str, dict] = {}

    def seed_number(self, org_id: str, number: dict, counts: dict) -> None:
        self._numbers.setdefault(org_id, []).append(number)
        self._counts[number["id"]] = counts

    def numbers(self, org_id: str) -> list[dict]:
        return self._numbers.get(org_id, [])

    def counts(self, number_id: str) -> dict:
        return self._counts.get(number_id, {})


class DbDeliverabilitySource:
    """Production source: numbers from the table, counts from quality_events."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    def numbers(self, org_id: str) -> list[dict]:
        from sqlalchemy import select

        from app.db.models.number import Number

        session = self._session_factory()
        try:
            rows = session.execute(select(Number).where(Number.vertical.isnot(None))).scalars().all()
            # NOTE: numbers aren't org-columned yet; filter by org via a number->org map in prod.
            return [{"id": str(n.id), "label": n.label, "quality_rating": n.quality_rating,
                     "tier": n.messaging_limit_tier, "status": n.status} for n in rows]
        finally:
            session.close()

    def counts(self, number_id: str) -> dict:
        from sqlalchemy import func, select

        from app.db.models.quality_event import QualityEvent

        session = self._session_factory()
        try:
            rows = session.execute(
                select(QualityEvent.event_type, func.count())
                .where(QualityEvent.number_id == number_id).group_by(QualityEvent.event_type)
            ).all()
            return {etype: n for etype, n in rows}
        finally:
            session.close()


@dataclass(slots=True)
class DeliverabilityReport:
    org_id: str
    numbers: list[NumberSLA]
    generated_at: Any


class DeliverabilityReporter:
    def __init__(self, *, source: DeliverabilitySource) -> None:
        self._source = source

    def report(self, org_id: str) -> DeliverabilityReport:
        slas = []
        for n in self._source.numbers(org_id):
            c = self._source.counts(n["id"])
            slas.append(NumberSLA(
                number_id=n["id"], label=n.get("label"), quality_rating=n.get("quality_rating", "UNKNOWN"),
                tier=n.get("tier"), status=n.get("status", "unknown"),
                sent=c.get("sent", 0), delivered=c.get("delivered", 0), read=c.get("read", 0),
                answered=c.get("answered", 0), blocked=c.get("blocked", 0),
                reported=c.get("reported", 0), failed=c.get("failed", 0),
            ))
        return DeliverabilityReport(org_id=org_id, numbers=slas, generated_at=utcnow())
