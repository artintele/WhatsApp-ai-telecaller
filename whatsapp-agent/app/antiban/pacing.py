"""Step 4: pacing — warm-up ramp, number rotation, send-window enforcement.

Real Phase-2 logic:
  * the warm-up state machine (``start_warmup`` / ``advance_warmup``) ramps a number's
    daily cap 50 -> 250 -> 1,000 (one rung per GREEN day) then graduates to ACTIVE,
    where the cap tracks Meta's messaging tier (1k -> 10k -> 100k -> unlimited);
  * ``WarmupPacer`` enforces the 8 AM–9 PM send window, the per-contact frequency
    cap, and each number's daily cap, picking an eligible number from the pool.

The gate still depends only on the ``Pacer`` Protocol. ``StubPacer`` stays the
no-DB default the gate falls back to.

Phase: 2.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Protocol, runtime_checkable

from app.antiban.gate import OutboundRequest, StageResult
from app.utils.time_windows import is_within_send_hours, utcnow

ACTIVE, WARMING, PAUSED = "active", "warming", "paused"

# Local warm-up cap ladder (rungs climbed one per GREEN day while WARMING).
WARMUP_LADDER = [50, 250, 1000]
# Daily caps per Meta messaging tier once ACTIVE (None = unlimited).
TIER_CAP: dict[str, int | None] = {
    "TIER_250": 250,
    "TIER_1K": 1000,
    "TIER_10K": 10000,
    "TIER_100K": 100000,
    "TIER_UNLIMITED": None,
}
_TIER_AT_LEAST_1K = {"TIER_1K", "TIER_10K", "TIER_100K", "TIER_UNLIMITED"}


@dataclass(slots=True)
class PacingDecision:
    allowed: bool
    number_id: str | None
    reason: str


@runtime_checkable
class Pacer(Protocol):
    def acquire(self, contact_id: Any, *, now: datetime) -> PacingDecision: ...


# --- warm-up state machine ---------------------------------------------------


def start_warmup(number: Any, *, now: datetime) -> None:
    number.status = WARMING
    number.daily_send_cap = WARMUP_LADDER[0]
    number.warmup_started_at = now
    if not number.quality_rating:
        number.quality_rating = "UNKNOWN"


def advance_warmup(number: Any, *, now: datetime) -> None:
    """Climb the warm-up ladder / track tier. Only ramps while quality is GREEN.

    Pausing/throttling and terminal states are owned by the circuit breaker — this
    never un-pauses a number.
    """
    if number.status in (PAUSED, "restricted", "disabled"):
        return
    if number.warmup_started_at is None:
        start_warmup(number, now=now)
        return
    if number.quality_rating != "GREEN":
        return  # ramp only on healthy days

    if number.status == WARMING:
        days = max(0, (now - number.warmup_started_at).days)
        rung = min(days, len(WARMUP_LADDER) - 1)
        target = WARMUP_LADDER[rung]
        if number.daily_send_cap is None or number.daily_send_cap < target:
            number.daily_send_cap = target
        # Graduate at the top rung once Meta tier supports it.
        if rung == len(WARMUP_LADDER) - 1 and (number.messaging_limit_tier in _TIER_AT_LEAST_1K):
            number.status = ACTIVE

    if number.status == ACTIVE:
        number.daily_send_cap = TIER_CAP.get(number.messaging_limit_tier or "TIER_1K", 1000)


# --- counters ----------------------------------------------------------------


@runtime_checkable
class CounterStore(Protocol):
    def count(self, key: str, day: date) -> int: ...
    def incr(self, key: str, day: date) -> int: ...


class InMemoryCounterStore:
    def __init__(self) -> None:
        self._c: dict[tuple[str, date], int] = {}

    def count(self, key: str, day: date) -> int:
        return self._c.get((key, day), 0)

    def incr(self, key: str, day: date) -> int:
        self._c[(key, day)] = self.count(key, day) + 1
        return self._c[(key, day)]


# --- pacers ------------------------------------------------------------------


class StubPacer:
    """Conservative no-DB default: single number, low per-contact + warm-up caps."""

    def __init__(self, *, per_contact_cap: int = 1, warmup_cap: int = 50, number_id: str = "pool-0") -> None:
        self.per_contact_cap = per_contact_cap
        self.warmup_cap = warmup_cap
        self.number_id = number_id
        self._per_contact: dict[tuple[Any, date], int] = {}
        self._per_day: dict[date, int] = {}

    def acquire(self, contact_id: Any, *, now: datetime) -> PacingDecision:
        day = now.date()
        day_count = self._per_day.get(day, 0)
        if day_count >= self.warmup_cap:
            return PacingDecision(False, self.number_id, f"warm-up cap {self.warmup_cap}/day reached")
        key = (contact_id, day)
        contact_count = self._per_contact.get(key, 0)
        if contact_count >= self.per_contact_cap:
            return PacingDecision(False, self.number_id, f"per-contact cap {self.per_contact_cap}/day reached")
        self._per_day[day] = day_count + 1
        self._per_contact[key] = contact_count + 1
        return PacingDecision(True, self.number_id, "within caps")


class WarmupPacer:
    """Real pacer: send-window + per-contact cap + per-number daily cap over a pool."""

    def __init__(
        self,
        *,
        numbers: Iterable[Any],
        store: CounterStore | None = None,
        per_contact_cap: int = 1,
        start_hour: int = 8,
        end_hour: int = 21,
        rotate: bool = False,
    ) -> None:
        self._numbers = list(numbers)
        self._store = store or InMemoryCounterStore()
        self.per_contact_cap = per_contact_cap
        self.start_hour = start_hour
        self.end_hour = end_hour
        self.rotate = rotate  # round-robin across the pool (multi-number rotation at scale)
        self._cursor = 0

    def _eligible(self, number: Any, day: date) -> bool:
        if number.status not in (ACTIVE, WARMING):
            return False
        if number.quality_rating == "RED":
            return False
        cap = number.daily_send_cap
        if cap is not None and self._store.count(f"num:{number.id}", day) >= cap:
            return False
        return True

    def acquire(self, contact_id: Any, *, now: datetime) -> PacingDecision:
        if not is_within_send_hours(now, self.start_hour, self.end_hour):
            return PacingDecision(False, None, "outside_send_window")

        day = now.date()
        contact_key = f"contact:{contact_id}"
        if self._store.count(contact_key, day) >= self.per_contact_cap:
            return PacingDecision(False, None, f"per-contact cap {self.per_contact_cap}/day reached")

        count = len(self._numbers)
        order = range(count)
        if self.rotate and count:
            order = [(self._cursor + i) % count for i in range(count)]
        for idx in order:
            number = self._numbers[idx]
            if self._eligible(number, day):
                if self.rotate:
                    self._cursor = (idx + 1) % count
                self._store.incr(f"num:{number.id}", day)
                self._store.incr(contact_key, day)
                return PacingDecision(True, str(number.id), "within caps")

        return PacingDecision(False, None, "no_available_number")


def check(pacer: Pacer, req: OutboundRequest) -> StageResult:
    now = req.now or utcnow()
    decision = pacer.acquire(getattr(req.contact, "id", None), now=now)
    return StageResult("pacing", decision.allowed, decision.reason, {"number_id": decision.number_id})
