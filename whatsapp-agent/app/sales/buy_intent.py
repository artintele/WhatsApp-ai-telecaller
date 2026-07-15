"""Buy-intent scoring + per-org threshold tuning.

Turns an inbound message into a 0–1 buy-intent score, then compares it against a
per-org threshold an admin tunes from the console. A higher threshold means the
agent only flags the hottest leads (fewer human handoffs); a lower threshold flags
more eagerly (more handoffs, fewer missed buyers).

The scorer sits behind a Protocol with a deterministic rule-based MOCK double
(reuses the existing classifier). A fine-tuned model can replace it via config
without touching callers — keep the abstraction.

Phase: 6.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from app.rag.classify import Emotion, classify

# Per-emotion base contribution to the buy-intent score. Buying signals score high;
# negative/neutral emotions contribute nothing (a complaint is not a purchase).
_SIGNAL_WEIGHTS: dict[Emotion, float] = {
    Emotion.READY_TO_BUY: 0.90,
    Emotion.PRICE_SENSITIVE: 0.55,
    Emotion.INTERESTED: 0.35,
    Emotion.CONFUSED: 0.10,
    Emotion.NEUTRAL: 0.0,
    Emotion.FRUSTRATED: 0.0,
    Emotion.CHURN_RISK: 0.0,
    Emotion.DISTRESS: 0.0,
}

DEFAULT_THRESHOLD = 0.6


@dataclass(slots=True)
class BuyIntentScore:
    score: float
    emotion: str
    intent: str
    signals: list[str] = field(default_factory=list)


@dataclass(slots=True)
class BuyIntentDecision:
    score: float
    threshold: float
    is_buy_intent: bool
    emotion: str
    intent: str
    signals: list[str] = field(default_factory=list)


@runtime_checkable
class BuyIntentScorer(Protocol):
    def score(self, text: str | None) -> BuyIntentScore: ...


class RuleBasedBuyIntentScorer:
    """Deterministic stand-in built on the rule classifier. Offline + reproducible;
    swap for a fine-tuned model (same Protocol) when one is available."""

    def score(self, text: str | None) -> BuyIntentScore:
        c = classify(text)
        base = _SIGNAL_WEIGHTS.get(c.emotion, 0.0)
        # Multiple buying keywords raise confidence a little (capped); no boost from
        # a zero-weight emotion so complaints never drift into "buy intent".
        boost = min(0.05 * max(0, len(c.matched) - 1), 0.1) if base > 0 else 0.0
        value = round(min(1.0, base + boost), 3)
        return BuyIntentScore(score=value, emotion=c.emotion.value, intent=c.intent,
                              signals=list(c.matched))


# --- per-org threshold registry (mirrors rotation.set_org_strategy) ----------

_ORG_THRESHOLD: dict[str, float] = {}

# Optional persistence hook (production): called as hook(org_id, {"threshold":..}
# or {"hot_terms":[..]}) after every tuning change so it survives restarts.
_persist_hook = None


def set_persist_hook(hook) -> None:
    global _persist_hook
    _persist_hook = hook


def set_org_threshold(org_id: str, threshold: float) -> float:
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0.0 and 1.0")
    _ORG_THRESHOLD[org_id] = float(threshold)
    if _persist_hook is not None:
        _persist_hook(org_id, {"threshold": _ORG_THRESHOLD[org_id]})
    return _ORG_THRESHOLD[org_id]


def threshold_for(org_id: str) -> float:
    return _ORG_THRESHOLD.get(org_id, DEFAULT_THRESHOLD)


def clear_thresholds() -> None:
    """Reset all per-org overrides (used by tests)."""
    _ORG_THRESHOLD.clear()


# --- per-org sector hot terms (set when a sector pack is applied) -------------
# When an org's sector hot-signal/keyword appears in a message, the lead is far more
# likely to be hot, so we boost the score. Keeps the scorer generic; the sector tuning
# lives here, per org.
_ORG_HOT_TERMS: dict[str, list[str]] = {}
_SECTOR_BOOST = 0.4


def set_org_hot_terms(org_id: str, terms: list[str]) -> None:
    _ORG_HOT_TERMS[org_id] = [t.lower() for t in terms if t]
    if _persist_hook is not None:
        _persist_hook(org_id, {"hot_terms": _ORG_HOT_TERMS[org_id]})


def clear_hot_terms() -> None:
    _ORG_HOT_TERMS.clear()


class BuyIntentEvaluator:
    def __init__(self, scorer: BuyIntentScorer) -> None:
        self._scorer = scorer

    def evaluate(self, org_id: str, text: str | None) -> BuyIntentDecision:
        s = self._scorer.score(text)
        score, signals = s.score, list(s.signals)
        # Sector-aware boost: a configured hot term in the message lifts the score.
        terms = _ORG_HOT_TERMS.get(org_id)
        if terms and text:
            hits = [t for t in terms if t in text.lower()]
            if hits:
                score = round(min(1.0, score + _SECTOR_BOOST), 3)
                signals += [f"sector:{h}" for h in hits]
        threshold = threshold_for(org_id)
        return BuyIntentDecision(
            score=score, threshold=threshold, is_buy_intent=score >= threshold,
            emotion=s.emotion, intent=s.intent, signals=signals,
        )


# Process-wide default evaluator (rule-based). Callers that don't inject one use this.
_default_evaluator = BuyIntentEvaluator(RuleBasedBuyIntentScorer())


def evaluate(org_id: str, text: str | None) -> BuyIntentDecision:
    """Convenience: evaluate with the default rule-based scorer + the org threshold
    (and the sector hot-term boost, applied inside the evaluator)."""
    return _default_evaluator.evaluate(org_id, text)
