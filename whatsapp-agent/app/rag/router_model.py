"""Dual-model routing: routine vs complex, behind one interface.

Routine turns (FAQ / confirm / remind) go to the cheaper/faster model; complex
turns (negotiation, complaint, multi-part, long) go to the stronger model. The
caller only sees ``ModelRouter.generate(...)`` — it never picks a client itself.

Phase: 1.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.rag.llm_clients import LLMClient

# Words that signal a complex turn (English + romanized Hindi).
_COMPLEX_HINTS = frozenset(
    {
        "refund", "complaint", "cancel", "legal", "fraud", "dispute", "escalate",
        "angry", "lawyer", "negotiate", "discount", "expensive", "compare",
        "shikayat", "mehnga", "wapas", "paisa wapas",
    }
)
_LONG_QUERY_CHARS = 280


@dataclass(slots=True)
class RoutingDecision:
    tier: str  # "routine" | "complex"
    reason: str


def classify_complexity(text: str, *, intent: str | None = None) -> RoutingDecision:
    lowered = (text or "").lower()
    if intent in {"complaint", "negotiation", "escalation"}:
        return RoutingDecision("complex", f"intent={intent}")
    if any(hint in lowered for hint in _COMPLEX_HINTS):
        return RoutingDecision("complex", "complex keyword")
    if len(text or "") > _LONG_QUERY_CHARS:
        return RoutingDecision("complex", "long query")
    return RoutingDecision("routine", "default routine")


@dataclass(slots=True)
class Generation:
    text: str
    tier: str


class ModelRouter:
    """Routes to the routine or complex client behind a single ``generate``."""

    def __init__(self, *, routine: LLMClient, complex: LLMClient) -> None:
        self._routine = routine
        self._complex = complex

    def select(self, decision: RoutingDecision) -> LLMClient:
        return self._complex if decision.tier == "complex" else self._routine

    async def generate(
        self,
        *,
        system: str,
        user: str,
        query: str | None = None,
        intent: str | None = None,
        temperature: float = 0.3,
    ) -> Generation:
        decision = classify_complexity(query if query is not None else user, intent=intent)
        client = self.select(decision)
        text = await client.complete(system=system, user=user, temperature=temperature)
        return Generation(text=text, tier=decision.tier)
