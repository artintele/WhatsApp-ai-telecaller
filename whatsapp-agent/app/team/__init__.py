"""Team + operator-account store.

A single ``Member`` record is both a console **operator account** (username +
hashed password + RBAC role) and a sales **rep** for lead rotation (skills,
working hours, timezone, open-lead capacity). One store, two consumers:
``app.api.routes.team`` manages it; ``app.sales.rotation`` routes leads over it.

Phase: 6.
"""

from __future__ import annotations

from app.team.store import (
    ROLES,
    InMemoryTeamStore,
    Member,
    TeamStore,
    seed_team_store,
)

__all__ = ["ROLES", "InMemoryTeamStore", "Member", "TeamStore", "seed_team_store"]
