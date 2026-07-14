"""Billing summary — turns the org's plan + usage into a billing summary (org-scoped).

Pricing comes entirely from the org's plan record; usage is assembled from recorded
outcomes + conversation count.

Phase: 5 (Stage 1).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_billing_plan, get_outcome_recorder, get_repo, require_operator
from app.api.schemas import OperatorOut
from app.billing.metering import PricingEngine, Usage, plan_from_record

router = APIRouter(tags=["billing"])


@router.get("/billing/summary")
def billing_summary(operator: OperatorOut = Depends(require_operator),
                    repo=Depends(get_repo)):
    org_id = operator.org_id
    record = get_billing_plan(org_id)
    plan = plan_from_record(record["plan_type"], record["params"])

    outcome_counts: dict[str, int] = {}
    for o in get_outcome_recorder().outcomes(org_id):
        outcome_counts[o.type] = outcome_counts.get(o.type, 0) + 1
    usage = Usage(outcome_counts=outcome_counts,
                  conversations=len(repo.list_conversations(org_id=org_id, limit=100000)))

    summary = PricingEngine().summarize(org_id, plan=plan, usage=usage, currency=record["currency"])
    return {
        "org_id": summary.org_id, "plan": summary.plan, "currency": summary.currency,
        "total": str(summary.total),
        "lines": [{"label": ln.label, "quantity": ln.quantity, "unit_price": str(ln.unit_price),
                   "amount": str(ln.amount)} for ln in summary.lines],
    }
