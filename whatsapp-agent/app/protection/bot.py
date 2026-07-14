"""Bot-attack helpers: timestamp freshness (replay), honeypot fields, challenge.

Signature verification lives in ``app.core.security`` (verify_meta_signature) and is
applied per-endpoint where the secret is known.

Phase: 5.
"""

from __future__ import annotations

import time
from typing import Any


def timestamp_fresh(value: Any, *, max_skew: int = 300, now: float | None = None) -> bool:
    """True if a request timestamp (epoch seconds or ISO-8601) is within max_skew."""
    current = now if now is not None else time.time()
    ts: float | None = None
    if isinstance(value, (int, float)):
        ts = float(value)
    elif isinstance(value, str) and value:
        try:
            ts = float(value)
        except ValueError:
            from datetime import datetime

            try:
                ts = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return False
    if ts is None:
        return False
    return abs(current - ts) <= max_skew


def honeypot_tripped(payload: Any, field: str) -> bool:
    """A bot filled a hidden field that humans never see -> reject."""
    return isinstance(payload, dict) and bool(payload.get(field))
