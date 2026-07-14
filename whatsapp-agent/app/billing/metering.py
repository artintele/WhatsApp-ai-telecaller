"""Pluggable metering/pricing — outcome-based or per-conversation, behind one interface.

No pricing is hardcoded in business logic: a plan + its params come from the org's
billing_plan record, and the PricingEngine turns usage into a billing summary. Add a
new plan by implementing ``MeteringPlan``.

Phase: 5 (Stage 1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol, runtime_checkable

OUTCOME_BASED = "outcome_based"
PER_CONVERSATION = "per_conversation"


@dataclass(slots=True)
class Usage:
    outcome_counts: dict[str, int] = field(default_factory=dict)
    conversations: int = 0


@dataclass(slots=True)
class BillingLine:
    label: str
    quantity: int
    unit_price: Decimal
    amount: Decimal


@dataclass(slots=True)
class BillingSummary:
    org_id: str
    plan: str
    currency: str
    lines: list[BillingLine]
    total: Decimal


@runtime_checkable
class MeteringPlan(Protocol):
    name: str

    def price(self, usage: Usage) -> list[BillingLine]: ...


class OutcomeBasedPlan:
    """Charge per billable outcome: params = {"prices": {outcome_type: unit_price}}."""

    name = OUTCOME_BASED

    def __init__(self, params: dict) -> None:
        self._prices = {k: Decimal(str(v)) for k, v in (params.get("prices") or {}).items()}

    def price(self, usage: Usage) -> list[BillingLine]:
        lines = []
        for outcome_type, count in sorted(usage.outcome_counts.items()):
            unit = self._prices.get(outcome_type)
            if unit is None or count <= 0:
                continue
            lines.append(BillingLine(label=outcome_type, quantity=count, unit_price=unit,
                                     amount=unit * count))
        return lines


class PerConversationPlan:
    """Charge per conversation: params = {"unit_price": <amount>}."""

    name = PER_CONVERSATION

    def __init__(self, params: dict) -> None:
        self._unit = Decimal(str(params.get("unit_price", 0)))

    def price(self, usage: Usage) -> list[BillingLine]:
        if usage.conversations <= 0:
            return []
        return [BillingLine(label="conversations", quantity=usage.conversations,
                            unit_price=self._unit, amount=self._unit * usage.conversations)]


_PLANS = {OUTCOME_BASED: OutcomeBasedPlan, PER_CONVERSATION: PerConversationPlan}


def plan_from_record(plan_type: str, params: dict) -> MeteringPlan:
    if plan_type not in _PLANS:
        raise ValueError(f"unknown billing plan: {plan_type!r}")
    return _PLANS[plan_type](params or {})


class PricingEngine:
    def summarize(self, org_id: str, *, plan: MeteringPlan, usage: Usage,
                  currency: str = "INR") -> BillingSummary:
        lines = plan.price(usage)
        total = sum((line.amount for line in lines), Decimal("0"))
        return BillingSummary(org_id=org_id, plan=plan.name, currency=currency, lines=lines, total=total)
