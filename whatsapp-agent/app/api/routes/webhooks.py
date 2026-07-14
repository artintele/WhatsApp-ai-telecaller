"""Inbound WhatsApp webhook: messages + delivery/quality status callbacks.

GET  = Meta subscription handshake (verify token).
POST = signature-verified inbound; dispatched to the InboundProcessor (message →
reply via the gate; status → quality watch). Rate-limited by the protection
middleware (the /webhooks prefix is guarded).

Phase: 5 (Stage 0B).
"""

from __future__ import annotations

import hmac
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse

from app.api.deps import get_inbound_processor
from app.core.config import Settings, get_settings
from app.core.security import verify_meta_signature

router = APIRouter()


@router.get("")
def verify(request: Request, settings: Settings = Depends(get_settings)):
    q = request.query_params
    token = settings.whatsapp_webhook_verify_token
    if (
        q.get("hub.mode") == "subscribe"
        and token
        and hmac.compare_digest(q.get("hub.verify_token", ""), token)  # constant-time
    ):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="verification failed")


@router.post("")
async def receive(request: Request, settings: Settings = Depends(get_settings),
                  processor=Depends(get_inbound_processor)):
    raw = await request.body()
    # Verify Meta's signature over the RAW body BEFORE parsing (fail-closed).
    if not verify_meta_signature(raw, request.headers.get("X-Hub-Signature-256"),
                                 settings.whatsapp_webhook_app_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid signature")
    try:
        body = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid JSON body")
    return await processor.process(body)
