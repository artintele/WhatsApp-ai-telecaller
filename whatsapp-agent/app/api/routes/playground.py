"""Playground API — operator test-chats their org's agent in a sandbox (no real sends).

Org comes from the session; the reply is grounded in the org's own KB and is never
delivered to a customer.

Phase: 6.
"""

from __future__ import annotations

import httpx
import structlog
from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_playground, require_operator
from app.api.schemas import OperatorOut

router = APIRouter(tags=["playground"])
_log = structlog.get_logger(__name__)

# A momentary upstream blip (model overloaded / network) shouldn't dump a raw error into
# the chat — show a human, retryable line instead.
_TRANSIENT_REPLY = "I'm having a brief connection hiccup — could you send that again in a moment?"


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, (httpx.TransportError, TimeoutError))


class PlaygroundIn(BaseModel):
    text: str
    # Prior turns so the agent has memory: [{role: "user"|"assistant", content: str}, …].
    history: list[dict] = []


@router.post("/playground/chat")
async def playground_chat(body: PlaygroundIn, operator: OperatorOut = Depends(require_operator)):
    try:
        res = await get_playground().chat(org_id=operator.org_id, text=body.text,
                                          history=body.history[-12:])
    except Exception as exc:  # LLM/embedding provider failure
        _log.warning("playground_chat_failed", org_id=operator.org_id, error=str(exc))
        # Transient (e.g. Gemini 503/overloaded) -> graceful, retryable reply, not an error.
        if _is_transient(exc):
            return {"org_id": operator.org_id, "reply": _TRANSIENT_REPLY,
                    "grounded": False, "sent": False, "citations": []}
        # A real misconfiguration (bad key/model) -> surface it so the operator can fix it.
        raise HTTPException(
            status_code=502,
            detail=f"AI provider error: {type(exc).__name__}: {exc}. "
                   "Check LLM_PROVIDER + the API key/model in your .env (see backend logs).",
        )
    return {
        "org_id": operator.org_id,
        "reply": res.reply,
        "grounded": res.grounded,
        "sent": res.sent,  # always False — sandbox
        "citations": [{"source": c.source, "title": c.title, "source_uri": c.source_uri}
                      for c in res.citations],
    }
