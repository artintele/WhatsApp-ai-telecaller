"""BFSI config: RBI caller-identification rules, HMIS hooks, persona card.

RBI guidance requires automated callers to identify themselves; the agent states
it is an automated assistant up front.

Phase: 1.
"""

from __future__ import annotations

from app.verticals.base import VerticalConfig

CONFIG = VerticalConfig(
    name="bfsi",
    requires_caller_identification=True,
    caller_identification_line=(
        "I'm an automated assistant from Artintele (not a human agent)."
    ),
)
