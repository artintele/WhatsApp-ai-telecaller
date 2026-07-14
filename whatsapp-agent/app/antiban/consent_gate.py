"""Step 1: consent & opt-out gate.

Fail-closed: a contact is sendable only if explicitly contactable
(opted in AND not unsubscribed). Missing/unknown consent state -> blocked.

Phase: 1.
"""

from __future__ import annotations

from app.antiban.gate import OutboundRequest, StageResult
from app.services.consent import is_contactable


def check(req: OutboundRequest) -> StageResult:
    if is_contactable(req.contact):
        return StageResult("consent", True, "contactable")
    reason = "unsubscribed" if getattr(req.contact, "is_unsubscribed", False) else "not_opted_in"
    return StageResult("consent", False, reason)
