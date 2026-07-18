"""Meta (Facebook/Instagram) Lead Ads ingestion via the Graph API webhook.

Flow: verify the webhook signature (route layer) -> for each leadgen change, fetch
the full lead record from the Graph API -> map fields into a contact -> capture
consent into consent_events (DPDP) -> de-dupe -> emit ``lead.created``.

Everything external is behind a Protocol (lead fetcher, contact repo, event sink),
so this is fully testable with MOCK fixtures and no network/DB. Meta credentials are
read from settings (env) by the route/Graph fetcher, never hard-coded.

Phase: 5.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.services import consent as consent_service
from app.utils.time_windows import utcnow

EVENT_LEAD_CREATED = "lead.created"
SOURCE = "meta_lead_ad"

# Meta locale prefix -> our language code (best effort).
_LOCALE = {"en": "en", "hi": "hi", "ta": "ta", "te": "te", "kn": "kn", "bn": "bn",
           "mr": "mr", "gu": "gu", "ml": "ml", "pa": "pa", "or": "or"}


# --- MOCK fixtures ----------------------------------------------------------


def mock_lead_record(leadgen_id: str = "LEAD-123") -> dict:
    """A full Meta lead record as returned by GET /{leadgen_id}."""
    return {
        "id": leadgen_id,
        "created_time": "2026-06-23T10:00:00+0000",
        "form_id": "FORM-1",
        "ad_id": "AD-1",
        "field_data": [
            {"name": "full_name", "values": ["Asha Rao"]},
            {"name": "phone_number", "values": ["+91 98123 45670"]},
            {"name": "email", "values": ["asha@example.com"]},
            {"name": "locale", "values": ["ta_IN"]},
            {"name": "consent_to_contact", "values": ["I agree to be contacted on WhatsApp"]},
        ],
    }


def mock_webhook_body(leadgen_id: str = "LEAD-123", page_id: str = "PAGE-1",
                      form_id: str = "FORM-1") -> dict:
    """A Meta leadgen webhook payload (entry/changes)."""
    return {
        "object": "page",
        "entry": [
            {
                "id": page_id,
                "time": 1750671600,
                "changes": [
                    {
                        "field": "leadgen",
                        "value": {
                            "leadgen_id": leadgen_id, "form_id": form_id, "page_id": page_id,
                            "ad_id": "AD-1", "created_time": 1750671600,
                        },
                    }
                ],
            }
        ],
    }


# --- field mapping ----------------------------------------------------------


def _normalize_phone(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    return digits or None


def _map_locale(value: str | None) -> str | None:
    if not value:
        return None
    return _LOCALE.get(value.split("_")[0].lower())


# Lead-form question keys that carry the treatment/surgery of interest.
_SURGERY_KEYS = ("surgery", "treatment", "procedure", "service", "interest", "department")


def _slug(value: str | None) -> str | None:
    if not value:
        return None
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_") or None


def map_field_data(field_data: list[dict]) -> dict:
    """Flatten Meta field_data and map to our contact fields."""
    raw = {f.get("name"): (f.get("values") or [None])[0] for f in (field_data or [])}
    full_name = raw.get("full_name") or " ".join(
        x for x in (raw.get("first_name"), raw.get("last_name")) if x
    ) or None
    consent_text = next((v for k, v in raw.items() if k and "consent" in k.lower()), None)
    # The surgery/treatment the ad asked about, from any matching form question.
    surgery_raw = next((v for k, v in raw.items()
                        if k and any(s in k.lower() for s in _SURGERY_KEYS) and v), None)
    return {
        "wa_id": _normalize_phone(raw.get("phone_number")),
        "full_name": full_name,
        "email": raw.get("email"),
        "preferred_language": _map_locale(raw.get("locale")),
        "consent_text": consent_text,
        "surgery": _slug(surgery_raw),
        "raw": raw,
    }


def _parse_time(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("+0000", "+00:00").replace("Z", "+00:00"))
        except ValueError:
            return utcnow()
    return utcnow()


# --- collaborators ----------------------------------------------------------


@runtime_checkable
class LeadFetcher(Protocol):
    async def fetch(self, leadgen_id: str) -> dict: ...


class MockLeadFetcher:
    """Returns a fixture instead of calling the Graph API."""

    def __init__(self, record: dict | None = None) -> None:
        self._record = record

    async def fetch(self, leadgen_id: str) -> dict:
        record = dict(self._record) if self._record else mock_lead_record(leadgen_id)
        record["id"] = leadgen_id
        return record


class GraphLeadFetcher:
    """Fetches the full lead record from the Meta Graph API (page access token from env)."""

    def __init__(self, *, access_token: str, graph_version: str = "v20.0", client: Any | None = None):
        self._token = access_token
        self._version = graph_version
        self._client = client

    async def fetch(self, leadgen_id: str) -> dict:
        import httpx

        client = self._client or httpx.AsyncClient(base_url="https://graph.facebook.com", timeout=30.0)
        resp = await client.get(
            f"/{self._version}/{leadgen_id}",
            params={"access_token": self._token, "fields": "field_data,created_time,form_id,ad_id"},
        )
        resp.raise_for_status()
        return resp.json()


@runtime_checkable
class EventSink(Protocol):
    def emit(self, event_type: str, payload: dict) -> None: ...


class LeadRepository(Protocol):
    def find_contact(self, org_id: str, wa_id: str) -> Any | None: ...
    def add(self, instance: Any) -> None: ...  # also the consent-event sink
    def seen_lead(self, leadgen_id: str) -> bool: ...
    def mark_lead_seen(self, leadgen_id: str) -> None: ...


class InMemoryLeadRepository:
    """Dev/test repo: contacts keyed by (org_id, wa_id), lead idempotency set."""

    def __init__(self) -> None:
        self.contacts: dict[tuple[str, str], Any] = {}
        self.consent_events: list[Any] = []
        self._seen: set[str] = set()

    def find_contact(self, org_id: str, wa_id: str) -> Any | None:
        return self.contacts.get((org_id, wa_id))

    def create_contact(self, *, org_id: str, wa_id: str, full_name: str | None,
                       email: str | None, preferred_language: str | None) -> Any:
        from app.db.models.contact import Contact

        contact = Contact(
            id=uuid.uuid4(), org_id=org_id, wa_id=wa_id,
            phone_e164=f"+{wa_id}" if wa_id else None,
            full_name=full_name, vertical="default", preferred_language=preferred_language,
            is_opted_in=False, is_unsubscribed=False,
            attributes={"org_id": org_id, "email": email, "source": SOURCE},
        )
        self.contacts[(org_id, wa_id)] = contact
        return contact

    def add(self, instance: Any) -> None:  # consent events
        self.consent_events.append(instance)

    def seen_lead(self, leadgen_id: str) -> bool:
        return leadgen_id in self._seen

    def mark_lead_seen(self, leadgen_id: str) -> None:
        self._seen.add(leadgen_id)


# --- ingestor ---------------------------------------------------------------


@dataclass(slots=True)
class IngestResult:
    contact: Any | None
    created: bool
    consent_logged: bool
    skipped: bool = False
    reason: str = ""


class MetaLeadsIngestor:
    def __init__(self, *, repo: Any, fetcher: LeadFetcher, events: Any | None = None,
                 org_resolver: Any = None) -> None:
        self._repo = repo
        self._fetcher = fetcher
        self._events = events
        # page_id -> org_id; defaults to a single tenant if unmapped.
        self._org_resolver = org_resolver or (lambda page_id: "org-demo")

    def ingest_lead(self, record: dict, *, org_id: str) -> IngestResult:
        leadgen_id = record.get("id")
        if leadgen_id and self._repo.seen_lead(leadgen_id):
            return IngestResult(None, False, False, skipped=True, reason="duplicate_lead")

        fields = map_field_data(record.get("field_data", []))
        wa_id = fields["wa_id"]
        if not wa_id:
            return IngestResult(None, False, False, skipped=True, reason="no_phone")

        contact = self._repo.find_contact(org_id, wa_id)
        created = contact is None
        if created:
            contact = self._repo.create_contact(
                org_id=org_id, wa_id=wa_id, full_name=fields["full_name"],
                email=fields["email"], preferred_language=fields["preferred_language"],
            )
        elif fields["full_name"] and not getattr(contact, "full_name", None):
            contact.full_name = fields["full_name"]

        # DPDP: explicit consent captured at the lead form -> append to the ledger.
        consent_service.opt_in(
            self._repo, contact, source=SOURCE, legal_basis="lead_form_consent",
            source_text=fields["consent_text"], occurred_at=_parse_time(record.get("created_time")),
            context={"leadgen_id": leadgen_id, "form_id": record.get("form_id"),
                     "page_id": record.get("page_id"), "ad_id": record.get("ad_id")},
        )

        if leadgen_id:
            self._repo.mark_lead_seen(leadgen_id)
        if self._events is not None:
            self._events.emit(EVENT_LEAD_CREATED, {
                "org_id": org_id, "contact_id": str(getattr(contact, "id", None)), "wa_id": wa_id,
                "source": SOURCE, "leadgen_id": leadgen_id, "form_id": record.get("form_id"),
                "campaign_id": record.get("ad_id"), "page_id": record.get("page_id"),
                "full_name": fields["full_name"], "surgery": fields.get("surgery"),
                "created": created, "occurred_at": utcnow().isoformat(),
            })
        return IngestResult(contact, created, True)

    async def fetch_and_ingest(self, change_value: dict) -> IngestResult:
        leadgen_id = change_value.get("leadgen_id")
        record = await self._fetcher.fetch(leadgen_id)
        record.setdefault("form_id", change_value.get("form_id"))
        record["page_id"] = change_value.get("page_id")
        org_id = self._org_resolver(change_value.get("page_id"))
        return self.ingest_lead(record, org_id=org_id)


def iter_leadgen_changes(body: dict):
    """Yield each leadgen change value from a Meta webhook body."""
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") == "leadgen":
                yield change.get("value", {})


def parse_page_org_map(value: str | None) -> dict[str, str]:
    """Parse "pageid:org,pageid2:org2" into a {page_id: org_id} map."""
    out: dict[str, str] = {}
    for pair in (value or "").split(","):
        if ":" in pair:
            page_id, org_id = (p.strip() for p in pair.split(":", 1))
            if page_id and org_id:
                out[page_id] = org_id
    return out


def make_org_resolver(*, page_map: dict[str, str], default_org: str):
    """Resolve a Meta page_id to its org, falling back to the default tenant."""
    def resolve(page_id: str | None) -> str:
        return page_map.get(page_id or "", default_org)

    return resolve
