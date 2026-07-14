"""AI sales agent.

Given a conversation, it searches the org's ACTIVE products through the shared
``knowledge_fetch`` and composes a best-fit pitch grounded ONLY in real catalog
chunks (the grounded composer never invents features/prices; with no catalog match
it hands off instead of inventing). It detects buy-intent with a tunable threshold
and, on intent, logs a Sales Inquiry to the CRM and emits a ``lead.intent`` event.

Language-aware via the multilingual module; industry-agnostic — the catalog defines
the domain.

Phase: 5.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.rag import language as language_mod
from app.rag.classify import classify
from app.rag.compose import compose_reply
from app.rag.fetch import Citation, knowledge_fetch
from app.sales.catalog import PRODUCT_FILTER
from app.sales.events import EVENT_LEAD_INTENT
from app.sales.intent import DEFAULT_THRESHOLD, score_intent


@dataclass(slots=True)
class SalesResult:
    pitch: str
    grounded: bool
    language: str
    intent_score: float
    buy_intent: bool
    product_id: str | None
    logged: bool
    code_switched: bool = False
    citations: list[Citation] = field(default_factory=list)


class SalesAgent:
    def __init__(
        self,
        *,
        embedder: Any,
        store: Any,
        router: Any,
        crm: Any | None = None,
        events: Any | None = None,
        vertical: str = "education",
        intent_threshold: float = DEFAULT_THRESHOLD,
        top_k: int = 4,
        min_score: float = 0.0,
    ) -> None:
        self._embedder = embedder
        self._store = store
        self._router = router
        self._crm = crm
        self._events = events
        self._vertical = vertical
        self._threshold = intent_threshold
        self._top_k = top_k
        self._min_score = min_score

    async def pitch(
        self,
        query: str,
        *,
        org_id: str,
        contact: Any | None = None,
        conversation: Any | None = None,
        language: str | None = None,
    ) -> SalesResult:
        signal = language_mod.analyze(query)
        lang = language or language_mod.resolve_language(signal.language, org_id)

        # Search ONLY this org's active products, via the one shared fetch.
        fetched = await knowledge_fetch(
            query, org_id=org_id, embedder=self._embedder, store=self._store,
            top_k=self._top_k, filters=dict(PRODUCT_FILTER), min_score=self._min_score,
        )
        chunks = fetched.chunks

        cls = classify(query)
        score = score_intent(query, emotion=cls.emotion)
        buy = score >= self._threshold

        # Grounded pitch over real catalog chunks (no chunks -> fallback, model not called).
        composed = await compose_reply(
            query, chunks, language=lang, vertical=self._vertical, router=self._router,
            emotion=cls.emotion, code_switched=signal.code_switched,
        )
        best_product_id = chunks[0].metadata.get("product_id") if chunks else None

        logged = False
        if buy and contact is not None and self._crm is not None:
            self._crm.record_sales_inquiry(
                getattr(contact, "id", None), org_id=org_id, product_id=best_product_id,
                intent_score=score, language=lang, conversation_id=getattr(conversation, "id", None),
            )
            if self._events is not None:
                self._events.emit(EVENT_LEAD_INTENT, {
                    "org_id": org_id, "contact_id": str(getattr(contact, "id", None)),
                    "product_id": best_product_id, "intent_score": score, "language": lang,
                })
            logged = True

        return SalesResult(
            pitch=composed.reply, grounded=composed.grounded, language=lang, intent_score=score,
            buy_intent=buy, product_id=best_product_id, logged=logged,
            code_switched=signal.code_switched, citations=[c.citation for c in chunks],
        )
