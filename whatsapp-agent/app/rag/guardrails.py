"""Guardrails: DPDP PII masking + unsafe-content screen.

Pure, rule-based (no model). Applied to outbound replies (don't leak PII, don't
emit unsafe content) and available for sanitizing inbound text before logging.

Phase: 1.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# India-centric PII patterns (DPDP). Order matters: mask the most specific first.
_PII_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("aadhaar", re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("card", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("phone", re.compile(r"\b(?:\+?91[\-\s]?)?[6-9]\d{9}\b")),
]

# Minimal unsafe-content screen (placeholder list; expanded later).
_UNSAFE = re.compile(
    r"\b(kill yourself|suicide|bomb|terror|child\s*porn|csam)\b", re.IGNORECASE
)


@dataclass(slots=True)
class GuardResult:
    text: str
    safe: bool
    pii_found: list[str] = field(default_factory=list)
    reason: str = ""


def mask_pii(text: str) -> tuple[str, list[str]]:
    """Replace detected PII with ``[REDACTED:<kind>]``; return (masked, kinds)."""
    if not text:
        return "", []
    found: list[str] = []
    masked = text
    for kind, pattern in _PII_PATTERNS:
        if pattern.search(masked):
            found.append(kind)
            masked = pattern.sub(f"[REDACTED:{kind}]", masked)
    return masked, found


def is_unsafe(text: str) -> bool:
    return bool(text) and bool(_UNSAFE.search(text))


def screen_inbound(text: str) -> GuardResult:
    """Sanitize inbound text for logging/processing (mask PII, flag unsafe)."""
    masked, found = mask_pii(text or "")
    unsafe = is_unsafe(text or "")
    return GuardResult(text=masked, safe=not unsafe, pii_found=found,
                       reason="unsafe_content" if unsafe else "")


def guard_outbound(reply: str) -> GuardResult:
    """Final check on a generated reply before it leaves the system."""
    if is_unsafe(reply or ""):
        return GuardResult(text="", safe=False, reason="unsafe_content")
    masked, found = mask_pii(reply or "")
    return GuardResult(text=masked, safe=True, pii_found=found)
