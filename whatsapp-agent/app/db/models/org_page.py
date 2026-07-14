"""org_pages — a public markdown page per org (offers / FAQ / status).

Served read-only at a public slug; edited via an operator-auth endpoint. Stores the
raw markdown only — no secrets or internal data.

Phase: 5.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class OrgPage(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "org_pages"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        UniqueConstraint("slug", name="uq_org_pages_slug"),
        Index("ix_org_pages_org_id", "org_id"),
    )
