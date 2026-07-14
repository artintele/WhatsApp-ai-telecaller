"""Stage 1.2: deliverability SLA reporter."""

from __future__ import annotations

from app.analytics.deliverability import DeliverabilityReporter, InMemoryDeliverabilitySource


def _reporter():
    src = InMemoryDeliverabilitySource()
    src.seed_number("org-a", {"id": "n1", "label": "Primary", "quality_rating": "GREEN",
                              "tier": "TIER_10K", "status": "active"},
                    {"sent": 1000, "delivered": 900, "read": 450, "answered": 90,
                     "blocked": 50, "reported": 10, "failed": 50})
    src.seed_number("org-b", {"id": "n9", "quality_rating": "RED", "status": "paused"}, {"sent": 10})
    return DeliverabilityReporter(source=src)


def test_sla_rates_computed_and_org_scoped():
    report = _reporter().report("org-a")
    assert report.org_id == "org-a" and len(report.numbers) == 1
    sla = report.numbers[0]
    assert sla.delivery_rate == 0.9          # 900/1000
    assert sla.read_rate == 0.5              # 450/900
    assert sla.answer_rate == 0.1            # 90/900
    assert sla.block_rate == 0.05            # 50/1000
    assert round(sla.report_rate, 2) == 0.01

    # Other org's number isn't in this report.
    assert all(n.number_id != "n9" for n in report.numbers)
    assert len(_reporter().report("org-b").numbers) == 1
