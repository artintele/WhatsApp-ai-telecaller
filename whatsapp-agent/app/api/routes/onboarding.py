"""Onboarding API — paste business text, add URLs, upload PDFs/images into the KB.

Org is taken from the authenticated session (never the body), so an operator only
ever feeds their own org's knowledge base. Files arrive base64-encoded in JSON
(no multipart dep). Each call returns the source's ingestion status; GET /sources
lists per-source status for the console.

Phase: 6.
"""

from __future__ import annotations

import base64
import binascii

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_business_profiles, get_ingestion_service, require_operator
from app.api.schemas import OperatorOut

router = APIRouter(tags=["onboarding"])


class ProfileIn(BaseModel):
    name: str | None = None
    details: str | None = None
    policies: str | None = None
    hours: dict = Field(default_factory=dict)
    locations: list[dict] = Field(default_factory=list)
    # Questions the AI asks to qualify a lead before pitching (budget, size, timeline…).
    qualification_questions: list[str] = Field(default_factory=list)
    # Humanize AI auto-replies with a deliberate pause before sending (0 = instant).
    ai_reply_delay_seconds: int = 0
    # How the agent behaves: receptionist | sales | marketing | owner (Part A).
    role_mode: str = "sales"
    # Set when a sector pack is applied (Part C): the sector key + its call-to-action.
    sector: str | None = None
    cta: str | None = None
    # The agent's first-turn greeting ({business_name} filled at render time).
    opener: str | None = None


class TextIn(BaseModel):
    label: str = "business-details"
    text: str


class UrlIn(BaseModel):
    url: str


class FileIn(BaseModel):
    filename: str
    content_b64: str
    media_type: str = "image/png"   # images only


def _decode(b64: str) -> bytes:
    try:
        return base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="content_b64 is not valid base64")


def _out(rec):
    return {"id": rec.id, "kind": rec.kind, "label": rec.label,
            "status": rec.status.value, "chunks": rec.chunks, "detail": rec.detail}


@router.put("/onboarding/profile")
def upsert_profile(body: ProfileIn, operator: OperatorOut = Depends(require_operator)):
    profiles = get_business_profiles()
    # Merge only the fields the client actually sent — a partial update must not wipe
    # unsent fields (e.g. updating role_mode must keep locations/hours/KB profile).
    merged = dict(profiles.get(operator.org_id, {}))
    merged.update(body.model_dump(exclude_unset=True))
    profiles[operator.org_id] = merged
    # One AI config for the whole platform: mirror it onto the voice telecaller.
    from app.core.config import get_settings
    from app.integrations.voice_bridge.persona_sync import sync_voice_persona

    voice_synced = sync_voice_persona(merged, get_settings())
    return {"org_id": operator.org_id, "voice_synced": voice_synced, **merged}


@router.get("/onboarding/profile")
def get_profile(operator: OperatorOut = Depends(require_operator)):
    return {"org_id": operator.org_id, **get_business_profiles().get(operator.org_id, {})}


@router.get("/onboarding/sectors")
def list_sectors(operator: OperatorOut = Depends(require_operator)):
    """Sector packs an org can apply (keywords + qualification questions + CTA + role)."""
    from app.agent.sector_packs import SECTORS

    return [{"key": p.key, "name": p.name, "role_mode": p.role_mode, "cta": p.cta,
             "keywords": p.keywords, "qualification_questions": p.qualification_questions,
             "opener": p.opener}
            for p in SECTORS.values()]


@router.get("/onboarding/openers")
def get_openers(operator: OperatorOut = Depends(require_operator)):
    """The agent's opening lines for this org: sector-neutral channel variants plus the
    org's sector opener, with {business_name} filled from the profile."""
    from app.agent.openers import channel_openers

    profile = get_business_profiles().get(operator.org_id, {})
    business = profile.get("name") or "our business"
    return {
        "business_name": business,
        "channels": channel_openers(business_name=business),
        "sector": profile.get("sector"),
        "sector_opener": (profile.get("opener") or "").replace("{business_name}", business) or None,
    }


@router.post("/onboarding/sectors/{sector_key}/apply")
def apply_sector_pack(sector_key: str, operator: OperatorOut = Depends(require_operator)):
    """Seed a sector pack onto this org's profile (role_mode + qualification questions + CTA)."""
    from app.agent.sector_packs import SECTORS, apply_sector

    pack = SECTORS.get(sector_key)
    if pack is None:
        raise HTTPException(status_code=404, detail="sector not found")
    profile = apply_sector(get_business_profiles(), operator.org_id, pack)
    # Make the buy-intent scorer sector-aware: its hot signals/keywords now boost scores.
    from app.sales.buy_intent import set_org_hot_terms

    set_org_hot_terms(operator.org_id, pack.hot_signals + pack.keywords)
    # One AI config for the whole platform: mirror it onto the voice telecaller.
    from app.core.config import get_settings
    from app.integrations.voice_bridge.persona_sync import sync_voice_persona

    voice_synced = sync_voice_persona(profile, get_settings())
    return {"org_id": operator.org_id, "voice_synced": voice_synced, **profile}


@router.post("/onboarding/ingest/text")
async def ingest_text(body: TextIn, operator: OperatorOut = Depends(require_operator)):
    rec = await get_ingestion_service().ingest_text(
        org_id=operator.org_id, label=body.label, text=body.text)
    return _out(rec)


@router.post("/onboarding/ingest/url")
async def ingest_url(body: UrlIn, operator: OperatorOut = Depends(require_operator)):
    rec = await get_ingestion_service().ingest_url(org_id=operator.org_id, url=body.url)
    return _out(rec)


@router.post("/onboarding/ingest/pdf")
async def ingest_pdf(body: FileIn, operator: OperatorOut = Depends(require_operator)):
    rec = await get_ingestion_service().ingest_pdf(
        org_id=operator.org_id, filename=body.filename, data=_decode(body.content_b64))
    return _out(rec)


@router.post("/onboarding/ingest/image")
async def ingest_image(body: FileIn, operator: OperatorOut = Depends(require_operator)):
    rec = await get_ingestion_service().ingest_image(
        org_id=operator.org_id, filename=body.filename, data=_decode(body.content_b64),
        media_type=body.media_type)
    return _out(rec)


@router.get("/onboarding/sources")
def list_sources(operator: OperatorOut = Depends(require_operator)):
    return {"org_id": operator.org_id,
            "sources": [_out(r) for r in get_ingestion_service().sources(operator.org_id)]}


@router.delete("/onboarding/sources/{source_id}", status_code=204)
def delete_source(source_id: str, operator: OperatorOut = Depends(require_operator)) -> None:
    if not get_ingestion_service().delete_source(operator.org_id, source_id):
        raise HTTPException(status_code=404, detail="source not found")
