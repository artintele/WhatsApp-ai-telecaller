"""team_members — sales reps a lead can be assigned to (org-scoped).

Doubles as the operator-account store: carries a console login (``username`` +
PBKDF2 ``password_hash``) and an RBAC ``role`` (owner / admin / agent) alongside the
routing inputs — availability (``is_available`` + ``working_hours`` evaluated in the
rep's ``timezone``), ``skills`` / ``vertical`` / ``weight``, and an open-lead capacity
cap (``max_open_leads``).

Phase: 5 (extended in Phase 6: role, login, timezone, capacity).
"""

from __future__ import annotations

from sqlalchemy import Boolean, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class TeamMember(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "team_members"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vertical: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Console account + RBAC. username NULL -> rotation-only rep (cannot log in).
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="agent", server_default="agent")
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    skills: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    # e.g. {"start_hour": 9, "end_hour": 18, "days": [0,1,2,3,4]} (Mon=0). {} = always on.
    working_hours: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)  # IANA tz; NULL -> UTC
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    max_open_leads: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (
        Index("ix_team_members_org_id", "org_id"),
        UniqueConstraint("username", name="uq_team_members_username"),
    )
