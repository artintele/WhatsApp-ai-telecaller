"""Spam/abuse heuristics for inbound messages and form/webhook submissions.

Rule-based and tunable (URL count, length, banned terms, floods, shouting). Returns
a verdict with reasons; the protector decides whether to block.

Phase: 5.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_URL = re.compile(r"https?://", re.IGNORECASE)
_CHAR_FLOOD = re.compile(r"(.)\1{15,}")
_BANNED = (
    "free money", "click here to win", "viagra", "crypto giveaway",
    "loan approved instantly", "earn $$$", "work from home $$$", "xxx ",
)


@dataclass(slots=True)
class SpamVerdict:
    is_spam: bool
    score: float
    reasons: list[str] = field(default_factory=list)


def assess_text(text: str | None, *, max_urls: int = 3, max_length: int = 4000) -> SpamVerdict:
    body = text or ""
    low = body.lower()
    reasons: list[str] = []

    urls = len(_URL.findall(body))
    if urls > max_urls:
        reasons.append(f"too_many_urls:{urls}")
    if len(body) > max_length:
        reasons.append("too_long")
    if any(term in low for term in _BANNED):
        reasons.append("banned_terms")
    if _CHAR_FLOOD.search(body):
        reasons.append("char_flood")

    letters = [c for c in body if c.isalpha()]
    if len(letters) > 20 and sum(1 for c in letters if c.isupper()) / len(letters) > 0.8:
        reasons.append("all_caps")

    score = min(1.0, 0.4 * len(reasons))
    return SpamVerdict(is_spam=bool(reasons), score=score, reasons=reasons)


def extract_text(payload) -> str:
    """Flatten a submission payload into a single text blob for assessment."""
    if isinstance(payload, str):
        return payload
    if isinstance(payload, dict):
        return " ".join(str(v) for v in payload.values() if isinstance(v, (str, int, float)))
    return str(payload or "")
