"""Buy-intent scoring with a tunable threshold.

Combines the emotion classification with explicit purchase keywords (English +
romanized Indic) into a 0..1 score. The sales agent compares it to a configurable
threshold to decide whether to log a Sales Inquiry.

Phase: 5.
"""

from __future__ import annotations

from typing import Any

DEFAULT_THRESHOLD = 0.6

# Emotion -> base intent score.
_EMOTION_SCORE = {
    "ready_to_buy": 0.9,
    "price_sensitive": 0.6,
    "interested": 0.45,
}

# Explicit purchase signals (industry-agnostic; English + romanized Indic).
_BUY_KEYWORDS = (
    "buy", "purchase", "order", "checkout", "sign me up", "sign up", "enrol", "enroll",
    "book now", "pay now", "make payment", "take my payment", "i'm in", "let's do it",
    "kharid", "le lunga", "payment kaise", "abhi lena",
)


def score_intent(text: str | None, *, emotion: Any = None) -> float:
    """Return a 0..1 buy-intent score."""
    low = (text or "").lower()
    emotion_key = getattr(emotion, "value", str(emotion)) if emotion is not None else ""
    score = _EMOTION_SCORE.get(emotion_key, 0.0)
    if any(kw in low for kw in _BUY_KEYWORDS):
        score = max(score, 0.85)
    return score
