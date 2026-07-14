"""RagReplyEngine — the live inbound brain.

Implements the InboundProcessor's ReplyEngine: classify the inbound, escalate to a
human on frustration/distress, otherwise answer grounded in the org's KB (the real
LLM responder when a key is set, else a deterministic grounded summary), pausing a
configurable few seconds first so the auto-reply feels human rather than instant.

Honest-AI: escalation hands off to a human (the bot goes silent) rather than
pretending; the disclosed handoff happens when the human replies.

Phase: 6.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.agent.playground import _grounded_from_chunks
from app.rag.classify import classify
from app.rag.fetch import knowledge_fetch
from app.rag.language import detect


@dataclass(slots=True)
class Reply:
    reply: str
    handoff: bool = False
    escalate: bool = False
    language: str = "en"
    reason: str = ""


class RagReplyEngine:
    def __init__(self, *, embedder: Any, store: Any,
                 responder: Callable[[str, list, str], Awaitable[str]] | None = None,
                 profiles: Callable[[], dict] | None = None, top_k: int = 4,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._embedder = embedder
        self._store = store
        self._responder = responder
        self._profiles = profiles
        self._top_k = top_k
        self._sleep = sleep

    def _delay_for(self, org_id: str) -> int:
        if not self._profiles:
            return 0
        try:
            return int((self._profiles() or {}).get(org_id, {}).get("ai_reply_delay_seconds", 0) or 0)
        except (TypeError, ValueError):
            return 0

    async def answer(self, text: str, *, org_id: str, contact: Any, conversation: Any) -> Reply:
        language = detect(text)
        # Frustration / distress routes to a human — the AI stays silent.
        c = classify(text)
        if c.escalate:
            return Reply(reply="", handoff=True, escalate=True, language=language,
                         reason=f"emotion:{c.emotion.value}")

        try:
            fetched = await knowledge_fetch(text, org_id=org_id, embedder=self._embedder,
                                            store=self._store, top_k=self._top_k)
            chunks = fetched.chunks
            reply = (await self._responder(text, chunks, org_id)) if self._responder is not None \
                else _grounded_from_chunks(text, chunks)
        except Exception as exc:  # provider/embedding failure -> hand off, never crash the loop
            return Reply(reply="", handoff=True, escalate=True, language=language,
                         reason=f"ai_error:{type(exc).__name__}")

        # Humanize: a deliberate pause before the reply is sent (config 0/3/5s).
        delay = self._delay_for(org_id)
        if delay > 0:
            await self._sleep(delay)
        return Reply(reply=reply, handoff=False, language=language)
