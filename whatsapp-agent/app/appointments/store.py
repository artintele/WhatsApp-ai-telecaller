"""In-memory per-org appointment slots + bookings (demo).

The slot grid is computed live — the next 7 days, hourly 10:00–17:00, as
"YYYY-MM-DD HH:MM" local time — so past slots age out without a scheduler.
``book()`` is the single hard slot-lock shared by chat and voice: it revalidates
the slot against the live grid and refuses a double-book under one lock, so two
channels can never take the same slot. Prod swaps a DB table with the same surface.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

SLOT_FMT = "%Y-%m-%d %H:%M"
DAYS_AHEAD = 7
OPEN_HOURS = range(10, 18)  # hourly slots 10:00 through 17:00


def slot_grid(now: datetime | None = None) -> list[str]:
    """Every valid future slot, ascending. Past slots (relative to ``now``) are
    skipped, so "today" only offers what's still bookable."""
    now = now or datetime.now()
    slots: list[str] = []
    for day_offset in range(DAYS_AHEAD):
        day = (now + timedelta(days=day_offset)).date()
        for hour in OPEN_HOURS:
            slot = datetime(day.year, day.month, day.day, hour)
            if slot > now:
                slots.append(slot.strftime(SLOT_FMT))
    return slots


class AppointmentStore:
    """Thread-safe per-org bookings over the live slot grid."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._booked: dict[str, dict[str, dict]] = {}  # org_id -> slot -> booking
        self._blocked: dict[str, set[str]] = {}  # org_id -> slots the doctor closed

    def list_open(self, org_id: str, limit: int = 12) -> list[str]:
        with self._lock:
            taken = set(self._booked.get(org_id, {})) | self._blocked.get(org_id, set())
        return [s for s in slot_grid() if s not in taken][:limit]

    def book(self, org_id: str, slot: str, phone: str, name: str | None = None,
             via: str = "chat", doctor: dict | None = None) -> bool:
        """The hard slot-lock: False when the slot is taken, doctor-blocked, OR not
        a valid future slot (malformed, past, or off-grid) — validated inside the
        lock so a concurrent chat + call race can't both win.

        ``doctor`` ({"name", "phone"}) is the clinician assigned to this slot; it
        rides on the booking so downstream automations can notify them."""
        with self._lock:
            org = self._booked.setdefault(org_id, {})
            if slot in org or slot in self._blocked.get(org_id, set()) or slot not in slot_grid():
                return False
            org[slot] = {"slot": slot, "phone": phone, "name": name, "via": via,
                         "doctor": doctor or None,
                         "ts": datetime.now(timezone.utc).isoformat()}
            return True

    def block(self, org_id: str, slot: str) -> dict:
        """Doctor closes a slot ("I'm not available at 3pm"): the slot leaves the
        open grid AND any existing booking there is cancelled so the customer can
        be told. Returns {"ok", "cancelled": booking|None}; ok False off-grid."""
        with self._lock:
            if slot not in slot_grid():
                return {"ok": False, "cancelled": None}
            self._blocked.setdefault(org_id, set()).add(slot)
            cancelled = self._booked.get(org_id, {}).pop(slot, None)
            return {"ok": True, "cancelled": dict(cancelled) if cancelled else None}

    def bookings(self, org_id: str) -> list[dict]:
        with self._lock:
            return sorted((dict(b) for b in self._booked.get(org_id, {}).values()),
                          key=lambda b: b["slot"])

    def cancel(self, org_id: str, slot: str) -> bool:
        with self._lock:
            return self._booked.get(org_id, {}).pop(slot, None) is not None

    def clear(self, org_id: str) -> None:
        with self._lock:
            self._booked.pop(org_id, None)
            self._blocked.pop(org_id, None)


_store: AppointmentStore | None = None


def get_appointment_store() -> AppointmentStore:
    """Process-wide store (chat, voice, and the console must see one calendar)."""
    global _store
    if _store is None:
        _store = AppointmentStore()
    return _store
