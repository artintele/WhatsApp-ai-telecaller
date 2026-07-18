"""content_assets — reusable media for follow-ups (reels, brochures, images, links).

A content asset is a piece of marketing/educational media a follow-up step can
attach: an Instagram reel (imported from the hospital's public Business account via
the Graph API), a brochure/PDF, an image/poster, or a plain link. Assets are tagged
(e.g. a surgery name) so a nurture playbook can pull the right content.

Phase: content library.
"""

from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class ContentAsset(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "content_assets"

    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # 'reel' | 'brochure' | 'image' | 'video' | 'link'
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 'instagram' | 'upload' | 'link' | 'manual'
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    # Provenance id (e.g. the Instagram media id) for idempotent re-imports.
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Free-form tags, e.g. ["knee_replacement", "cardiology"].
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
