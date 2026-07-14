"""Tests for Meta Lead Ads ingestion: mapping, consent, de-dupe, event, signature, webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")
os.environ.setdefault("META_APP_SECRET", "meta-test-secret")
os.environ.setdefault("META_VERIFY_TOKEN", "verify-123")

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.core.security import verify_meta_signature  # noqa: E402
from app.integrations.meta_leads import (  # noqa: E402
    EVENT_LEAD_CREATED,
    InMemoryLeadRepository,
    MetaLeadsIngestor,
    MockLeadFetcher,
    map_field_data,
    mock_lead_record,
    mock_webhook_body,
)
from app.main import app  # noqa: E402
from app.sales.events import InMemoryEventSink  # noqa: E402


def _ingestor():
    return MetaLeadsIngestor(repo=InMemoryLeadRepository(), fetcher=MockLeadFetcher(),
                             events=InMemoryEventSink())


# --- field mapping ----------------------------------------------------------

def test_field_mapping():
    fields = map_field_data(mock_lead_record()["field_data"])
    assert fields["wa_id"] == "919812345670"          # normalized, digits only
    assert fields["full_name"] == "Asha Rao"
    assert fields["email"] == "asha@example.com"
    assert fields["preferred_language"] == "ta"        # ta_IN -> ta
    assert "agree" in (fields["consent_text"] or "").lower()


# --- ingestion (the check) --------------------------------------------------

async def test_mock_lead_becomes_consented_contact_and_emits_event():
    agent = _ingestor()
    res = await agent.fetch_and_ingest(
        {"leadgen_id": "LEAD-1", "form_id": "FORM-1", "page_id": "PAGE-1"}
    )

    assert res.created is True and res.consent_logged is True
    contact = res.contact
    assert contact.wa_id == "919812345670"
    assert contact.is_opted_in is True               # consent flipped the cache
    assert contact.org_id == "org-demo"              # first-class tenant column
    assert contact.attributes["org_id"] == "org-demo"

    # consent ledger row, DPDP provenance.
    events = agent._repo.consent_events
    assert len(events) == 1
    assert events[0].event_type == "opt_in" and events[0].source == "meta_lead_ad"
    assert events[0].context["leadgen_id"] == "LEAD-1"

    # lead.created emitted.
    emitted = agent._events.events
    assert any(e["type"] == EVENT_LEAD_CREATED and e["payload"]["leadgen_id"] == "LEAD-1"
               and e["payload"]["created"] is True for e in emitted)


async def test_duplicate_lead_is_deduped():
    agent = _ingestor()
    await agent.fetch_and_ingest({"leadgen_id": "LEAD-9", "page_id": "PAGE-1"})
    again = await agent.fetch_and_ingest({"leadgen_id": "LEAD-9", "page_id": "PAGE-1"})

    assert again.skipped is True and again.reason == "duplicate_lead"
    assert len(agent._repo.consent_events) == 1            # no second consent row
    assert len(agent._events.events) == 1                  # no second lead.created


# --- signature --------------------------------------------------------------

def test_signature_verification():
    body = b'{"object":"page"}'
    good = "sha256=" + hmac.new(b"meta-test-secret", body, hashlib.sha256).hexdigest()
    assert verify_meta_signature(body, good, "meta-test-secret") is True
    assert verify_meta_signature(body, "sha256=deadbeef", "meta-test-secret") is False
    assert verify_meta_signature(body, None, "meta-test-secret") is False


# --- webhook (HTTP) ---------------------------------------------------------

def _sign(raw: bytes) -> str:
    return "sha256=" + hmac.new(b"meta-test-secret", raw, hashlib.sha256).hexdigest()


def test_webhook_handshake_and_signed_post():
    client = TestClient(app)

    # GET subscription handshake echoes the challenge.
    r = client.get("/webhooks/meta/leads",
                   params={"hub.mode": "subscribe", "hub.verify_token": "verify-123", "hub.challenge": "PING"})
    assert r.status_code == 200 and r.text == "PING"

    body = mock_webhook_body("LEAD-RT1")
    raw = json.dumps(body).encode()

    # Invalid signature is rejected.
    bad = client.post("/webhooks/meta/leads", content=raw,
                      headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=bad"})
    assert bad.status_code == 403

    # Valid signature -> processed.
    ok = client.post("/webhooks/meta/leads", content=raw,
                     headers={"Content-Type": "application/json", "X-Hub-Signature-256": _sign(raw)})
    assert ok.status_code == 200
    data = ok.json()
    assert data["processed"] == 1 and data["results"][0]["leadgen_id"] == "LEAD-RT1"


def test_webhook_rejects_bad_verify_token():
    client = TestClient(app)
    r = client.get("/webhooks/meta/leads",
                   params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "X"})
    assert r.status_code == 403
