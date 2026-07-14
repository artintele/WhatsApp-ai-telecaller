"""Public Meta Lead Ads webhook (Graph API).

GET  = subscription handshake (hub.challenge / verify token).
POST = signed leadgen notifications -> fetch + ingest each lead.

The POST sits behind a rate-limit dependency. NOTE: ``meta_webhook_rate_limit`` is a
minimal stand-in; the protection module (Prompt 19) owns real rate limiting and
replaces this seam — the public endpoint must not be unprotected in the meantime.

Phase: 5.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse

from app.api.deps import get_meta_ingestor
from app.core.config import Settings, get_settings
from app.core.security import verify_meta_signature
from app.integrations.meta_leads import iter_leadgen_changes
from app.protection import get_protector
from app.protection.middleware import client_ip

router = APIRouter(tags=["meta-leads"])


@router.get("/meta/leads")
def verify(request: Request, settings: Settings = Depends(get_settings)):
    q = request.query_params
    if (
        q.get("hub.mode") == "subscribe"
        and settings.meta_verify_token
        and q.get("hub.verify_token") == settings.meta_verify_token
    ):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="verification failed")


@router.post("/meta/leads")
async def receive(
    request: Request,
    settings: Settings = Depends(get_settings),
    ingestor=Depends(get_meta_ingestor),
):
    raw = await request.body()
    if not verify_meta_signature(raw, request.headers.get("X-Hub-Signature-256"), settings.meta_app_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid signature")

    body = json.loads(raw or b"{}")
    # Spam/honeypot screen on the webhook submission (rate limit is handled by middleware).
    verdict = get_protector().assess_submission(body, ip=client_ip(request), path=request.url.path)
    if not verdict.allowed:
        raise HTTPException(status_code=verdict.status, detail=verdict.reason)

    results = []
    for value in iter_leadgen_changes(body):
        res = await ingestor.fetch_and_ingest(value)
        results.append({
            "leadgen_id": value.get("leadgen_id"),
            "created": res.created,
            "skipped": res.skipped,
            "contact_id": str(getattr(res.contact, "id", None)) if res.contact else None,
        })
    return {"processed": len(results), "results": results}
