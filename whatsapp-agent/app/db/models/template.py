"""templates — WhatsApp message templates (HSM) registered with Meta via the BSP.

Templates are required to message a contact outside the 24h window (reminders,
opt-in confirmations). ``category`` and ``status`` mirror Meta's template model;
Phase 1 ships UTILITY reminders and opt-in confirmations.

Phase: 1.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

CATEGORIES = ("UTILITY", "MARKETING", "AUTHENTICATION")
STATUSES = ("PENDING", "APPROVED", "REJECTED", "PAUSED", "DISABLED")


class Template(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "templates"

    # WhatsApp template name (unique per language).
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    org_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    # Vertical owner, or NULL if shared across verticals.
    vertical: Mapped[str | None] = mapped_column(String(32), nullable=True)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")

    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    # Structured components (header/footer/buttons) and example params.
    components: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    # Template id assigned by Meta/360dialog after approval.
    provider_template_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Quality stats surfaced in the console (rating, block/report rates, counts).
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (
        UniqueConstraint("name", "language", name="uq_templates_name_language"),
        CheckConstraint(
            "category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION')", name="category_valid"
        ),
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'PAUSED', 'DISABLED')",
            name="status_valid",
        ),
    )
