"""Phase A: a Meta/Instagram ad lead auto-fires the surgery-enquiry nurture playbook."""

from __future__ import annotations

import asyncio
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

from app.api import deps  # noqa: E402
from app.integrations.meta_leads import (  # noqa: E402
    MockLeadFetcher,
    iter_leadgen_changes,
    map_field_data,
    mock_lead_record,
    mock_webhook_body,
)


def test_surgery_field_is_extracted():
    rec = mock_lead_record()
    rec["field_data"].append({"name": "which_surgery", "values": ["Knee Replacement"]})
    fields = map_field_data(rec["field_data"])
    assert fields["surgery"] == "knee_replacement"


def test_ad_lead_fires_template_first_nurture_with_matched_content():
    # Fresh singletons so the enroller writes into a clean operator repo.
    deps._repo = None
    deps._meta_ingestor = None
    repo = deps.get_repo()
    ingestor = deps.get_meta_ingestor()

    rec = mock_lead_record()
    rec["field_data"].append({"name": "surgery", "values": ["Knee Replacement"]})
    ingestor._fetcher = MockLeadFetcher(record=rec)

    change = next(iter_leadgen_changes(mock_webhook_body()))
    asyncio.run(ingestor.fetch_and_ingest(change))

    runs = [r for r in repo.list_playbook_runs(org_id="org-demo")
            if r["trigger_event"] == "ad_enquiry"]
    assert runs, "an ad lead should fire the ad_enquiry nurture"
    timeline = runs[0]["timeline"]
    # First touch is a template (compliant outside any 24h window).
    assert timeline[0]["template_name"], "first nurture step must be a template"
    # Content is matched to the lead's surgery (knee).
    reel = next((t for t in timeline if t.get("media")), None)
    assert reel is not None
    blob = f"{reel['media'].get('url', '')} {reel['media'].get('title', '')}".lower()
    assert "knee" in blob
