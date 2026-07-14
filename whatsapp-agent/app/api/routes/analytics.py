"""Analytics: overview + per-template / per-number breakdowns.

Phase: 4.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_deliverability_reporter, get_outcome_recorder, get_repo, require_operator
from app.api.schemas import AnalyticsOverview, NumberOut, OperatorOut, TemplateOut

router = APIRouter(tags=["analytics"])


@router.get("/analytics/pipeline")
def pipeline_intelligence(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    """Per-stage lead counts + assigned/unassigned split for the dashboard."""
    return repo.pipeline_overview(org_id=operator.org_id)


@router.get("/analytics/deliverability")
def deliverability_sla(operator: OperatorOut = Depends(require_operator)):
    """Per-number deliverability SLA (quality + delivery/read/answer/block/report rates)."""
    report = get_deliverability_reporter().report(operator.org_id)
    return {
        "org_id": report.org_id,
        "generated_at": report.generated_at.isoformat() if report.generated_at else None,
        "numbers": [
            {"number_id": s.number_id, "label": s.label, "quality_rating": s.quality_rating,
             "tier": s.tier, "status": s.status, "sent": s.sent, "delivered": s.delivered,
             "delivery_rate": round(s.delivery_rate, 4), "read_rate": round(s.read_rate, 4),
             "answer_rate": round(s.answer_rate, 4), "block_rate": round(s.block_rate, 4),
             "report_rate": round(s.report_rate, 4)}
            for s in report.numbers
        ],
    }


@router.get("/analytics/outcomes")
def outcomes_analytics(operator: OperatorOut = Depends(require_operator)):
    """Org-scoped billable-outcome rollup + recent outcomes (Wedge A)."""
    rows = get_outcome_recorder().outcomes(operator.org_id)
    by_type: dict[str, int] = {}
    for o in rows:
        by_type[o.type] = by_type.get(o.type, 0) + 1
    recent = [
        {"id": o.id, "type": o.type, "source": o.source, "contact_id": o.contact_id,
         "amount": str(o.amount) if o.amount is not None else None, "currency": o.currency,
         "occurred_at": o.occurred_at.isoformat() if o.occurred_at else None}
        for o in rows[-20:]
    ]
    return {"summary": {"total": len(rows), "by_type": by_type}, "recent": recent}


@router.get("/analytics/overview", response_model=AnalyticsOverview)
def overview(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.analytics_overview(org_id=operator.org_id)


@router.get("/analytics/templates", response_model=list[TemplateOut])
def template_analytics(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_templates(org_id=operator.org_id)


@router.get("/analytics/numbers", response_model=list[NumberOut])
def number_analytics(repo=Depends(get_repo), operator: OperatorOut = Depends(require_operator)):
    return repo.list_numbers(org_id=operator.org_id)


@router.get("/analytics/protection")
def protection_analytics(_: OperatorOut = Depends(require_operator)):
    """Inbound-protection rollup + recent events (rate limits, blocks, spam, bots)."""
    from app.protection import get_protector

    sink = get_protector().events
    recent = [
        {"kind": e.kind, "reason": e.reason, "ip": e.ip, "path": e.path, "score": e.score,
         "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None}
        for e in getattr(sink, "events", [])[-20:]
    ]
    summary = sink.summary() if hasattr(sink, "summary") else {"total": len(recent)}
    return {"summary": summary, "recent": recent}
