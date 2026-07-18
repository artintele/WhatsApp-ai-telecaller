"""contacts — a WhatsApp lead/customer.

One row per WhatsApp identity (``wa_id``). Consent is recorded immutably in
``consent_events``; the ``opt_in_*`` columns here are a denormalized cache of the
*current* consent state so the anti-ban gate can check it with a single read.

Phase: 1.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class Contact(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "contacts"

    # Tenant isolation boundary (first-class; backfilled from attributes.org_id).
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="org-demo")
    # WhatsApp identity. wa_id is the phone number in international digits, no '+'.
    wa_id: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True)

    profile_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Preferred reply language for the bilingual agent: 'hi', 'en', ...
    preferred_language: Mapped[str | None] = mapped_column(String(8), nullable=True)

    vertical: Mapped[str] = mapped_column(String(32), nullable=False)
    # Patient-lifecycle audience category (see app/services/audience.py). Drives
    # category-targeted sequences and broadcasts. Nullable = uncategorized.
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Link to the shared CRM customer record (write-back happens in services/crm).
    crm_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Denormalized current-consent cache (source of truth = consent_events).
    is_opted_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    opted_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_unsubscribed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (
        Index("ix_contacts_org_id", "org_id"),
        Index("ix_contacts_vertical", "vertical"),
        Index("ix_contacts_category", "category"),
    )
