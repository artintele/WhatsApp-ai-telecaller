"""Per-message RAG pipeline: language ID -> normalize -> guardrail (inbound) ->
retrieve -> compose -> guardrail (outbound).

Classifies emotion/intent, conditions tone, and routes frustrated/distress/
high-value conversations to a human queue instead of another bot turn. Emotion +
intent are logged to the contact's CRM record. Components (embedder, store, router,
crm) are injected; ``build_pipeline`` assembles production wiring lazily.

Phase: 1/2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.rag import classify, compose, guardrails
from app.rag import language as language_mod
from app.rag.fetch import Chunk, KnowledgeStore, knowledge_fetch
from app.rag.llm_clients import Embedder
from app.rag.router_model import ModelRouter
from app.services import crm as crm_service


@dataclass(slots=True)
class RagResult:
    reply: str
    language: str
    grounded: bool
    handoff: bool
    tier: str | None = None
    blocked: bool = False
    escalate: bool = False
    emotion: str = "neutral"
    intent: str = "chitchat"
    code_switched: bool = False
    reason: str = ""
    retrieved: list[Chunk] = field(default_factory=list)


class RagPipeline:
    def __init__(
        self,
        *,
        embedder: Embedder,
        store: KnowledgeStore,
        router: ModelRouter,
        crm: Any | None = None,
        top_k: int = 4,
        min_score: float = 0.2,
    ) -> None:
        self._embedder = embedder
        self._store = store
        self._router = router
        self._crm = crm
        self._top_k = top_k
        self._min_score = min_score

    async def answer(
        self,
        query: str,
        *,
        org_id: str,
        vertical: str = "education",
        filters: dict | None = None,
        language: str | None = None,
        contact: Any | None = None,
    ) -> RagResult:
        signal = language_mod.analyze(query)
        lang = language or language_mod.resolve_language(signal.language, org_id)

        inbound = guardrails.screen_inbound(query)
        if not inbound.safe:
            return RagResult(
                reply=compose.fallback_reply(lang), language=lang, grounded=False,
                handoff=True, blocked=True, escalate=True, reason="unsafe_inbound",
            )

        cls = classify.classify(query)
        if contact is not None and self._crm is not None:
            crm_service.log_emotion_intent(self._crm, contact, cls)

        high_value = contact is not None and crm_service.is_high_value(contact)
        if cls.escalate or high_value:
            # Route to a human queue — do NOT generate another bot turn (model not called).
            reason = "high_value" if high_value and not cls.escalate else f"emotion:{cls.emotion.value}"
            return RagResult(
                reply=compose.escalation_reply(lang, cls.emotion), language=lang, grounded=False,
                handoff=True, escalate=True, emotion=cls.emotion.value, intent=cls.intent,
                reason=f"handoff:{reason}",
            )

        normalized = language_mod.normalize_for_retrieval(query, lang)
        fetched = await knowledge_fetch(
            normalized, org_id=org_id, embedder=self._embedder, store=self._store,
            top_k=self._top_k, filters=filters, min_score=self._min_score,
        )
        hits = fetched.chunks

        # Compose sees the ORIGINAL query so it mirrors the user's exact register.
        composed = await compose.compose_reply(
            query, hits, language=lang, vertical=vertical, router=self._router,
            emotion=cls.emotion, code_switched=signal.code_switched,
        )

        guarded = guardrails.guard_outbound(composed.reply)
        if not guarded.safe:
            return RagResult(
                reply=compose.fallback_reply(lang), language=lang, grounded=composed.grounded,
                handoff=True, reason="unsafe_outbound", retrieved=hits, tier=composed.tier,
                emotion=cls.emotion.value, intent=cls.intent,
            )

        return RagResult(
            reply=guarded.text, language=lang, grounded=composed.grounded,
            handoff=composed.handoff, tier=composed.tier, retrieved=hits,
            emotion=cls.emotion.value, intent=cls.intent, code_switched=signal.code_switched,
        )


def build_pipeline(session: Any, *, settings: Any | None = None) -> RagPipeline:
    """Production wiring: the configured provider (``settings.llm_provider`` —
    sarvam / gemini / openai / groq) generates replies, OpenAI embeds, pgvector
    retrieves. Reads settings (env) lazily."""
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()

    from app.rag.fetch import PgVectorKnowledgeStore
    from app.rag.llm_clients import OpenAIClient, build_router

    openai = OpenAIClient.from_settings(settings)  # embeddings provider
    router = build_router(settings)  # chat brain — switchable by settings.llm_provider
    return RagPipeline(embedder=openai, store=PgVectorKnowledgeStore(session), router=router)
