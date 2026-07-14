"""Domain event sink for the sales capability.

``lead.intent`` is emitted when buy-intent is detected. The sink is a Protocol so
production publishes to a real bus (Redis/Kafka) and tests use an in-memory double.

Phase: 5.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

EVENT_LEAD_INTENT = "lead.intent"


@runtime_checkable
class EventSink(Protocol):
    def emit(self, event_type: str, payload: dict) -> None: ...


class InMemoryEventSink:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def emit(self, event_type: str, payload: dict) -> None:
        self.events.append({"type": event_type, "payload": payload})


class CompositeEventSink:
    """Fan a domain event out to several sinks/handlers (e.g. record + rotation + enroll)."""

    def __init__(self, *sinks) -> None:
        self._sinks = list(sinks)

    def emit(self, event_type: str, payload: dict) -> None:
        for sink in self._sinks:
            sink.emit(event_type, payload)


class LeadCreatedHandler:
    """On ``lead.created``: auto-assign the lead (rotation) and run an enroll hook.

    ``enroller`` is an optional callable(payload) for welcome-sequence enrollment;
    kept injectable so the in-memory path stays deterministic.
    """

    def __init__(self, rotator, *, enroller=None) -> None:
        self._rotator = rotator
        self._enroller = enroller

    def emit(self, event_type: str, payload: dict) -> None:
        if event_type != "lead.created":
            return
        self._rotator.assign(
            payload["org_id"],
            lead_key=payload.get("leadgen_id") or payload.get("contact_id"),
            contact_id=payload.get("contact_id"),
            vertical=payload.get("vertical"),
            source="lead.created",
        )
        if self._enroller is not None:
            self._enroller(payload)
