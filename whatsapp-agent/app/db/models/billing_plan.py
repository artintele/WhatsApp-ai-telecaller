"""billing_plans — per-org metering plan (outcome-based or per-conversation).

Pricing params live here (JSONB), never in business logic.

Phase: 5 (Stage 1).
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class BillingPlan(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "billing_plans"

    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_type: Mapped[str] = mapped_column(String(32), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR", server_default="INR")

    __table_args__ = (
        UniqueConstraint("org_id", name="uq_billing_plans_org_id"),
        CheckConstraint("plan_type IN ('outcome_based', 'per_conversation')", name="plan_type_valid"),
    )
