"""EdTech config: LMS scheduling hooks, playbook, persona card.

Phase: 1.
"""

from __future__ import annotations

from app.verticals.base import VerticalConfig

CONFIG = VerticalConfig(
    name="education",
    requires_caller_identification=False,
)
