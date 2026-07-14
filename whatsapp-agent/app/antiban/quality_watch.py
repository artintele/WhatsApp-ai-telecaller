"""Step 3: messaging-quality circuit breaker + quality poller.

Real Phase-2 logic backed by Number + quality_events:
  * ``poll_number`` reads a number's quality rating + messaging tier from the BSP
    (driven by the Celery poller);
  * ``ingest_signal`` feeds delivered/read/blocked/reported back in;
  * ``evaluate`` + ``apply_action`` are the circuit breaker — RED / high block- or
    report-rate auto-PAUSE a number; YELLOW / moderate block-rate THROTTLE it.

The gate still depends only on the ``QualityWatch`` Protocol. ``NumberQualityWatch``
adapts a Number row to it; ``StubQualityWatch`` stays the no-DB default the gate
falls back to.

Phase: 2.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Protocol, runtime_checkable

from app.antiban.gate import StageResult
from app.bsp.base import MessagingTier, QualityRating

# Number.status values (mirror app/db/models/number.py STATUSES).
ACTIVE, WARMING, PAUSED, RESTRICTED, DISABLED = "active", "warming", "paused", "restricted", "disabled"
_TERMINAL = {RESTRICTED, DISABLED}
# Cap a number drops back to when it resumes from a pause (re-enters warm-up).
RESUME_CAP = 50


@dataclass(slots=True)
class NumberHealth:
    number_id: str
    quality: QualityRating
    tier: MessagingTier
    healthy: bool


@runtime_checkable
class QualityWatch(Protocol):
    def current(self) -> NumberHealth: ...
    def is_healthy(self) -> bool: ...


class StubQualityWatch:
    """Conservative no-DB default: one healthy GREEN number on the lowest tier."""

    def __init__(
        self,
        *,
        number_id: str = "pool-0",
        quality: QualityRating = QualityRating.GREEN,
        tier: MessagingTier = MessagingTier.TIER_1K,
    ) -> None:
        self._health = NumberHealth(
            number_id=number_id, quality=quality, tier=tier, healthy=quality is not QualityRating.RED
        )

    def current(self) -> NumberHealth:
        return self._health

    def is_healthy(self) -> bool:
        return self._health.healthy


class NumberQualityWatch:
    """Adapts a Number row to the gate's QualityWatch Protocol."""

    def __init__(self, number: Any) -> None:
        self._n = number

    def current(self) -> NumberHealth:
        return NumberHealth(
            number_id=str(getattr(self._n, "id", "")),
            quality=QualityRating.parse(self._n.quality_rating),
            tier=MessagingTier.parse(self._n.messaging_limit_tier),
            healthy=self.is_healthy(),
        )

    def is_healthy(self) -> bool:
        return self._n.status in (ACTIVE, WARMING) and self._n.quality_rating != "RED"


def check(watch: QualityWatch) -> StageResult:
    health = watch.current()
    data = {"number_id": health.number_id, "quality": health.quality.value, "tier": health.tier.value}
    if watch.is_healthy():
        return StageResult("quality", True, f"{health.quality.value}/{health.tier.value}", data)
    return StageResult("quality", False, f"number unhealthy: {health.quality.value}", data)


# --- circuit breaker ---------------------------------------------------------


class CircuitAction(str, Enum):
    OK = "ok"
    THROTTLE = "throttle"
    PAUSE = "pause"
    RESUME = "resume"


@dataclass(slots=True)
class QualityThresholds:
    pause_block_rate: float = 0.10
    pause_report_rate: float = 0.03
    throttle_block_rate: float = 0.05
    min_volume: int = 20  # need this many sends before rate-based action


@dataclass(slots=True)
class SignalRates:
    sent: int = 0
    delivered: int = 0
    blocked: int = 0
    reported: int = 0

    @property
    def block_rate(self) -> float:
        return self.blocked / self.sent if self.sent else 0.0

    @property
    def report_rate(self) -> float:
        return self.reported / self.sent if self.sent else 0.0


@runtime_checkable
class QualityRepository(Protocol):
    def record_event(self, *, number_id: Any, event_type: str, old: Any = None,
                     new: Any = None, detail: dict | None = None) -> None: ...
    def recent_rates(self, number_id: Any) -> SignalRates: ...


class InMemoryQualityRepository:
    """Dev/test repository: keeps events in a list, rates settable directly."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self._rates: dict[str, SignalRates] = {}

    def record_event(self, *, number_id, event_type, old=None, new=None, detail=None) -> None:
        self.events.append({"number_id": str(number_id), "event_type": event_type,
                            "old": old, "new": new, "detail": detail or {}})

    def recent_rates(self, number_id) -> SignalRates:
        return self._rates.get(str(number_id), SignalRates())

    def set_rates(self, number_id, rates: SignalRates) -> None:  # test/seed helper
        self._rates[str(number_id)] = rates


def evaluate(number: Any, rates: SignalRates, *, thresholds: QualityThresholds | None = None) -> CircuitAction:
    """Decide the breaker action for a number given its rating + recent rates."""
    th = thresholds or QualityThresholds()
    rating = number.quality_rating

    if rating == "RED":
        return CircuitAction.PAUSE
    if rates.sent >= th.min_volume and (
        rates.block_rate >= th.pause_block_rate or rates.report_rate >= th.pause_report_rate
    ):
        return CircuitAction.PAUSE
    if rating == "YELLOW":
        return CircuitAction.THROTTLE
    if rates.sent >= th.min_volume and rates.block_rate >= th.throttle_block_rate:
        return CircuitAction.THROTTLE

    # Healthy.
    if number.status == PAUSED:
        return CircuitAction.RESUME
    return CircuitAction.OK


def apply_action(number: Any, action: CircuitAction) -> None:
    """Mutate the number's status/cap for the breaker action. Terminal states untouched."""
    if number.status in _TERMINAL:
        return
    if action is CircuitAction.PAUSE:
        number.status = PAUSED
        number.daily_send_cap = 0
    elif action is CircuitAction.THROTTLE:
        number.daily_send_cap = max(1, (number.daily_send_cap or RESUME_CAP) // 2)
    elif action is CircuitAction.RESUME:
        number.status = WARMING
        number.daily_send_cap = RESUME_CAP


def _run_breaker(number: Any, repo: QualityRepository, thresholds: QualityThresholds | None) -> CircuitAction:
    rates = repo.recent_rates(number.id)
    before = number.status
    action = evaluate(number, rates, thresholds=thresholds)
    apply_action(number, action)
    if number.status != before:
        repo.record_event(number_id=number.id, event_type="quality_update", old=before, new=number.status)
    return action


def ingest_signal(
    number: Any,
    event_type: str,
    *,
    repo: QualityRepository,
    thresholds: QualityThresholds | None = None,
    contact_id: Any = None,
    message_id: Any = None,
) -> CircuitAction:
    """Record a delivered/read/blocked/reported/failed signal and run the breaker."""
    repo.record_event(
        number_id=number.id, event_type=event_type,
        detail={"contact_id": str(contact_id) if contact_id else None,
                "message_id": str(message_id) if message_id else None},
    )
    return _run_breaker(number, repo, thresholds)


async def poll_number(
    number: Any, *, bsp: Any, repo: QualityRepository, thresholds: QualityThresholds | None = None
) -> CircuitAction:
    """Read rating + tier from the BSP, persist changes, and run the breaker."""
    rating = await bsp.get_quality_rating()
    tier = await bsp.get_messaging_tier()

    if rating.value != number.quality_rating:
        repo.record_event(number_id=number.id, event_type="quality_update",
                          old=number.quality_rating, new=rating.value)
        number.quality_rating = rating.value
    if tier.value != (number.messaging_limit_tier or "UNKNOWN"):
        repo.record_event(number_id=number.id, event_type="tier_change",
                          old=number.messaging_limit_tier, new=tier.value)
        number.messaging_limit_tier = tier.value

    return _run_breaker(number, repo, thresholds)


class DbQualityRepository:
    """Production repository over quality_events (SQLAlchemy session)."""

    def __init__(self, session: Any, *, window_hours: int = 24) -> None:
        self._session = session
        self._window = timedelta(hours=window_hours)

    def record_event(self, *, number_id, event_type, old=None, new=None, detail=None) -> None:
        from app.db.models.quality_event import QualityEvent

        self._session.add(QualityEvent(
            number_id=number_id, event_type=event_type, old_value=old, new_value=new, detail=detail or {}
        ))

    def recent_rates(self, number_id) -> SignalRates:
        from sqlalchemy import func, select

        from app.db.models.quality_event import QualityEvent

        since = datetime.now(timezone.utc) - self._window
        rows = self._session.execute(
            select(QualityEvent.event_type, func.count())
            .where(QualityEvent.number_id == number_id, QualityEvent.occurred_at >= since)
            .group_by(QualityEvent.event_type)
        ).all()
        counts = {etype: n for etype, n in rows}
        delivered = counts.get("delivered", 0)
        blocked = counts.get("blocked", 0)
        reported = counts.get("reported", 0)
        failed = counts.get("failed", 0)
        return SignalRates(sent=delivered + blocked + failed, delivered=delivered,
                           blocked=blocked, reported=reported)
