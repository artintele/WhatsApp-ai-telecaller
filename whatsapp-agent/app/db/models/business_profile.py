"""business_profiles — per-org onboarding details that seed the KB and power tools.

One row per org (unique ``org_id``). Free-text ``details``/``policies`` can be
ingested into ``kb_chunk``; ``hours`` and ``locations`` are structured so the
location action tool can answer "where are you?" with a real address + map link.

Phase: 6.
"""

from __future__ import annotations

from sqlalchemy import Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class BusinessProfile(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "business_profiles"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    policies: Mapped[str | None] = mapped_column(Text, nullable=True)
    # {"mon": "9-18", ...} or free-form; rendered to the customer as-is.
    hours: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    # [{"label": "HQ", "address": "...", "lat": 12.9, "lng": 77.5, "maps_url": "..."}]
    locations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (Index("ix_business_profiles_org_id", "org_id"),)
