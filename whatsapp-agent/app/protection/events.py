"""protection_event records + sink.

Each block/flag is emitted as a ProtectionEvent; the in-memory sink also rolls up
counts for the analytics view. Production persists to the protection_events table.

Phase: 5.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.utils.time_windows import utcnow

# kinds
RATE_LIMITED = "rate_limited"
BLOCKLIST = "blocklist"
SPAM = "spam"
BOT = "bot"


@dataclass(slots=True)
class ProtectionEvent:
    kind: str
    reason: str
    ip: str | None = None
    identifier: str | None = None
    path: str | None = None
    score: float = 1.0
    occurred_at: datetime | None = None


@runtime_checkable
class ProtectionEventSink(Protocol):
    def emit(self, event: ProtectionEvent) -> None: ...


class InMemoryProtectionEventSink:
    def __init__(self) -> None:
        self.events: list[ProtectionEvent] = []

    def emit(self, event: ProtectionEvent) -> None:
        if event.occurred_at is None:
            event.occurred_at = utcnow()
        self.events.append(event)

    def summary(self) -> dict:
        by_kind: dict[str, int] = {}
        for e in self.events:
            by_kind[e.kind] = by_kind.get(e.kind, 0) + 1
        return {"total": len(self.events), "by_kind": by_kind}


class DbProtectionEventSink:
    """Persist protection events to the protection_events table (one row per event)."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    def emit(self, event: ProtectionEvent) -> None:
        from app.db.models.protection_event import ProtectionEvent as ProtectionEventRow

        session = self._session_factory()
        try:
            session.add(ProtectionEventRow(
                kind=event.kind, reason=event.reason, ip=event.ip,
                identifier=event.identifier, path=event.path, score=event.score,
            ))
            session.commit()
        finally:
            session.close()
