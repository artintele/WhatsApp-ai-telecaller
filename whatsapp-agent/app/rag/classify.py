"""Emotion + intent classification.

Phase-2 taxonomy (one label per message, highest-priority match wins):
    interested, confused, price_sensitive, ready_to_buy, frustrated,
    churn_risk, distress  (plus neutral as the default)

Rule-based and multilingual (English + romanized/Devanagari Hindi) — a deterministic
stand-in for the fine-tuned classifier that lands later. ``frustrated`` and
``distress`` are flagged to escalate to a human; the rest stay in the bot flow.

Phase: 2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Emotion(str, Enum):
    NEUTRAL = "neutral"
    INTERESTED = "interested"
    CONFUSED = "confused"
    PRICE_SENSITIVE = "price_sensitive"
    READY_TO_BUY = "ready_to_buy"
    FRUSTRATED = "frustrated"
    CHURN_RISK = "churn_risk"
    DISTRESS = "distress"


# Emotion -> the sales/service intent it implies.
INTENT: dict[Emotion, str] = {
    Emotion.NEUTRAL: "chitchat",
    Emotion.INTERESTED: "inquiry",
    Emotion.CONFUSED: "clarification",
    Emotion.PRICE_SENSITIVE: "pricing",
    Emotion.READY_TO_BUY: "purchase",
    Emotion.FRUSTRATED: "complaint",
    Emotion.CHURN_RISK: "cancellation",
    Emotion.DISTRESS: "support",
}

# Emotions that must route to a human instead of another bot turn.
ESCALATE: frozenset[Emotion] = frozenset({Emotion.FRUSTRATED, Emotion.DISTRESS})

# Lexicons (lowercased substring match). Order below sets priority.
_LEXICON: dict[Emotion, tuple[str, ...]] = {
    Emotion.DISTRESS: (
        "suicide", "kill myself", "kill my self", "end my life", "self harm", "self-harm",
        "want to die", "marna chahta", "marna chahti", "jaan de", "jaan dene",
        "आत्महत्या", "मरना चाहता", "emergency help",
    ),
    Emotion.FRUSTRATED: (
        "angry", "furious", "frustrat", "worst", "terrible", "useless", "pathetic",
        "cheat", "fraud", "scam", "complaint", "complain", "ridiculous", "fed up",
        "disgust", "nonsense", "ghatiya", "bakwas", "bekaar", "bekar", "dhoka", "dhokha",
        "नाराज", "बकवास", "धोखा",
    ),
    Emotion.CHURN_RISK: (
        "cancel", "refund", "unsubscribe", "stop service", "money back", "close my account",
        "not interested anymore", "band kar", "wapas chahiye", "paisa wapas", "quit",
    ),
    Emotion.READY_TO_BUY: (
        "buy", "enroll", "sign me up", "sign up", "pay now", "make payment", "i am in",
        "i'm in", "let's do it", "lets do it", "book now", "ready to", "purchase",
        "kharid", "le lunga", "payment kaise", "enroll kar", "admission le",
    ),
    Emotion.PRICE_SENSITIVE: (
        "price", "cost", "fee", "fees", "expensive", "discount", "cheaper", "cheap",
        "emi", "installment", "instalment", "afford", "budget", "kitna", "kitni",
        "mehnga", "mehanga", "sasta", "offer", "scholarship", "kam ho", "daam",
        "कीमत", "फीस", "कितनी", "कितना", "दाम", "छूट", "सस्ता", "महंगा",
    ),
    Emotion.CONFUSED: (
        "confus", "don't understand", "dont understand", "not clear", "what do you mean",
        "how does", "how do i", "explain", "samajh nahi", "samjha nahi", "matlab",
        "clarify", "समझ नहीं",
    ),
    Emotion.INTERESTED: (
        "interested", "tell me more", "more details", "details", "info", "information",
        "want to know", "curious", "jankari", "jaankari", "batao", "know more",
    ),
}

_PRIORITY: tuple[Emotion, ...] = (
    Emotion.DISTRESS,
    Emotion.FRUSTRATED,
    Emotion.CHURN_RISK,
    Emotion.READY_TO_BUY,
    Emotion.PRICE_SENSITIVE,
    Emotion.CONFUSED,
    Emotion.INTERESTED,
)


@dataclass(slots=True)
class Classification:
    emotion: Emotion
    intent: str
    escalate: bool
    matched: list[str] = field(default_factory=list)


def classify(text: str | None) -> Classification:
    lowered = (text or "").lower()
    for emotion in _PRIORITY:
        hits = [kw for kw in _LEXICON[emotion] if kw in lowered]
        if hits:
            return Classification(
                emotion=emotion, intent=INTENT[emotion], escalate=emotion in ESCALATE, matched=hits
            )
    return Classification(emotion=Emotion.NEUTRAL, intent=INTENT[Emotion.NEUTRAL], escalate=False)
