"""Stage 1.3: pluggable metering — outcome-based + per-conversation plans."""

from __future__ import annotations

from decimal import Decimal

from app.billing.metering import (
    OUTCOME_BASED,
    PER_CONVERSATION,
    PricingEngine,
    Usage,
    plan_from_record,
)


def test_outcome_based_plan_prices_per_outcome():
    plan = plan_from_record(OUTCOME_BASED, {"prices": {"qualified_lead": 100, "conversion": 500}})
    usage = Usage(outcome_counts={"qualified_lead": 3, "conversion": 1, "ignored": 9})
    summary = PricingEngine().summarize("org-a", plan=plan, usage=usage, currency="INR")
    assert summary.total == Decimal("800")          # 3*100 + 1*500 (unknown type skipped)
    labels = {ln.label: ln.amount for ln in summary.lines}
    assert labels["qualified_lead"] == Decimal("300") and labels["conversion"] == Decimal("500")
    assert summary.plan == OUTCOME_BASED and summary.currency == "INR"


def test_per_conversation_plan_prices_by_volume():
    plan = plan_from_record(PER_CONVERSATION, {"unit_price": 5})
    summary = PricingEngine().summarize("org-a", plan=plan, usage=Usage(conversations=42))
    assert summary.total == Decimal("210") and summary.lines[0].quantity == 42


def test_switching_plan_changes_summary():
    usage = Usage(outcome_counts={"qualified_lead": 2}, conversations=100)
    outcome = PricingEngine().summarize(
        "o", plan=plan_from_record(OUTCOME_BASED, {"prices": {"qualified_lead": 100}}), usage=usage)
    per_conv = PricingEngine().summarize(
        "o", plan=plan_from_record(PER_CONVERSATION, {"unit_price": 5}), usage=usage)
    assert outcome.total == Decimal("200") and per_conv.total == Decimal("500")


def test_unknown_plan_rejected():
    import pytest

    with pytest.raises(ValueError):
        plan_from_record("mystery", {})
