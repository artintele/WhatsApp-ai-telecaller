"""24h session-window + daily send-window helpers.

Pure, timezone-aware time math — no DB, no I/O. ``now`` is injectable everywhere
so callers and tests stay deterministic. All datetimes are expected to be
timezone-aware (UTC for the session window).

The 24h *session window* is the WhatsApp customer-service rule: free-form replies
are allowed only while ``now < window_expires_at`` (= last inbound + 24h). Outside
it, only approved templates may be sent.

The daily *send window* (default 8 AM–9 PM, from settings) is the courtesy hours
for outbound; it is checked against local-time ``now``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

SESSION_WINDOW = timedelta(hours=24)


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


def window_expiry(inbound_at: datetime) -> datetime:
    """When a session window opened by an inbound at ``inbound_at`` expires."""
    return inbound_at + SESSION_WINDOW


def is_window_open(window_expires_at: datetime | None, now: datetime | None = None) -> bool:
    """True iff the 24h session window is still open.

    ``None`` expiry means no window has ever opened -> closed.
    """
    if window_expires_at is None:
        return False
    now = now or utcnow()
    return now < window_expires_at


def seconds_until_expiry(window_expires_at: datetime | None, now: datetime | None = None) -> float:
    """Seconds left in the window; 0.0 if closed/never opened."""
    if window_expires_at is None:
        return 0.0
    now = now or utcnow()
    return max(0.0, (window_expires_at - now).total_seconds())


def is_within_send_hours(now: datetime, start_hour: int = 8, end_hour: int = 21) -> bool:
    """True iff local-time ``now`` is within [start_hour, end_hour) courtesy hours."""
    return start_hour <= now.hour < end_hour
