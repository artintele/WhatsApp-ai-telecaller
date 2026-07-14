"""Language detection + Hinglish/romanized-Indic normalization.

Detects 11 Indic languages (served by Sarvam) plus English and romanized Hinglish,
rule-based and offline:
  * each Indic script has its own Unicode block -> Bengali, Gurmukhi(Punjabi),
    Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam;
  * Devanagari is shared by Hindi and Marathi -> Marathi marker words disambiguate,
    else Hindi;
  * Latin text with romanized-Hindi markers -> Hinglish; else English.

``normalize_hinglish`` canonicalizes common romanized spellings so the same query
embeds consistently. Brand/acronym terms are left untouched.

Phase: 3.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Language codes.
HINDI = "hi"
MARATHI = "mr"
BENGALI = "bn"
TAMIL = "ta"
TELUGU = "te"
KANNADA = "kn"
MALAYALAM = "ml"
GUJARATI = "gu"
PUNJABI = "pa"
ODIA = "or"
ASSAMESE = "as"
ENGLISH = "en"
HINGLISH = "hinglish"

# Indic languages supported via Sarvam (excludes en; hinglish is romanized Hindi).
INDIC_LANGUAGES = frozenset(
    {HINDI, MARATHI, BENGALI, TAMIL, TELUGU, KANNADA, MALAYALAM, GUJARATI, PUNJABI, ODIA, ASSAMESE}
)
LANGUAGES = INDIC_LANGUAGES | {ENGLISH, HINGLISH}

# English display names (used to instruct the model which language to reply in).
LANGUAGE_NAME = {
    HINDI: "Hindi",
    MARATHI: "Marathi",
    BENGALI: "Bengali",
    TAMIL: "Tamil",
    TELUGU: "Telugu",
    KANNADA: "Kannada",
    MALAYALAM: "Malayalam",
    GUJARATI: "Gujarati",
    PUNJABI: "Punjabi",
    ODIA: "Odia",
    ASSAMESE: "Assamese",
    ENGLISH: "English",
    HINGLISH: "Hinglish",
}

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
# Distinct Indic scripts, each mapping to one language (checked before Devanagari).
_SCRIPTS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"[ঀ-৿]"), BENGALI),     # Bengali/Assamese share this block
    (re.compile(r"[਀-੿]"), PUNJABI),     # Gurmukhi
    (re.compile(r"[઀-૿]"), GUJARATI),
    (re.compile(r"[଀-୿]"), ODIA),
    (re.compile(r"[஀-௿]"), TAMIL),
    (re.compile(r"[ఀ-౿]"), TELUGU),
    (re.compile(r"[ಀ-೿]"), KANNADA),
    (re.compile(r"[ഀ-ൿ]"), MALAYALAM),
]
# Marathi words to distinguish it from Hindi (both Devanagari).
_MARATHI_MARKERS = ("आहे", "नाही", "काय", "कसे", "कशी", "नमस्कार", "धन्यवाद", "कृपया", "तुम्ही", "मला")

_TOKEN = re.compile(r"[a-z]+", re.IGNORECASE)

# Distinctly romanized-Hindi tokens (not English words) — any one flips to Hinglish.
_HINGLISH_MARKERS = frozenset(
    {
        "hai", "hain", "ha", "haan", "nahi", "nahin", "nhi",
        "kya", "kyaa", "kyun", "kyon", "kaise", "kaisa", "kese",
        "kitna", "kitne", "kitni", "mujhe", "mera", "meri", "aap", "aapka", "aapke",
        "chahiye", "chahie", "karna", "karo", "kar", "krna", "ke", "ki", "ka", "ko",
        "mein", "hota", "hoga", "batao", "bataye", "jankari", "jaankari", "baare",
        "namaste", "dhanyavaad", "theek", "thik", "accha", "acha", "bhai", "ji",
        "fees", "paise", "rupaye",
    }
)

_NORMALIZE = {
    "nhi": "nahi",
    "nahin": "nahi",
    "kyaa": "kya",
    "kese": "kaise",
    "kaisa": "kaise",
    "krna": "karna",
    "kitne": "kitna",
    "kitni": "kitna",
    "jaankari": "jankari",
    "thik": "theek",
    "acha": "accha",
    "chahie": "chahiye",
    "plz": "please",
    "pls": "please",
}


@dataclass(slots=True)
class LanguageSignal:
    """Result of analysing a message.

    ``language`` is the primary language to reply in; ``code_switched`` is True when
    the message mixes scripts/languages (e.g. an Indic script with Latin text, or
    romanized Hindi mixed with English).
    """

    language: str
    code_switched: bool
    scripts: list[str]


def analyze(text: str | None) -> LanguageSignal:
    """Detect the primary language and whether the message is code-switched."""
    if not text or not text.strip():
        return LanguageSignal(ENGLISH, False, [])

    scripts: list[str] = []
    primary_indic: str | None = None
    for pattern, code in _SCRIPTS:
        if pattern.search(text):
            scripts.append(code)
            primary_indic = primary_indic or code
    if _DEVANAGARI.search(text):
        deva = MARATHI if any(m in text for m in _MARATHI_MARKERS) else HINDI
        scripts.append(deva)
        primary_indic = primary_indic or deva

    has_latin = bool(re.search(r"[A-Za-z]", text))
    has_hinglish = bool({t.lower() for t in _TOKEN.findall(text)} & _HINGLISH_MARKERS)

    if primary_indic:
        # Indic script + any Latin text -> code-switched (e.g. "I want தமிழ் classes").
        return LanguageSignal(primary_indic, has_latin, scripts)
    if has_hinglish:
        # Romanized Hindi mixed with English is itself code-switching.
        return LanguageSignal(HINGLISH, True, [HINGLISH])
    return LanguageSignal(ENGLISH, False, [ENGLISH])


def detect(text: str | None) -> str:
    """Primary language code (back-compat wrapper over ``analyze``)."""
    return analyze(text).language


def language_name(code: str) -> str:
    return LANGUAGE_NAME.get(code, "English")


def normalize_hinglish(text: str) -> str:
    """Lowercase, collapse whitespace, and canonicalize common romanized spellings."""
    if not text:
        return ""

    def repl(match: re.Match) -> str:
        return _NORMALIZE.get(match.group(0).lower(), match.group(0).lower())

    normalized = _TOKEN.sub(repl, text)
    return re.sub(r"\s+", " ", normalized).strip()


def normalize_for_retrieval(text: str, language: str) -> str:
    """Query normalization before embedding. Hinglish gets spelling canonicalization."""
    if language == HINGLISH:
        return normalize_hinglish(text)
    return re.sub(r"\s+", " ", (text or "")).strip()


# --- per-org active language policy -----------------------------------------


@dataclass(slots=True)
class LanguagePolicy:
    """Which languages an org serves, and the fallback when a detection is outside it."""

    allowed: frozenset[str]
    default: str = ENGLISH

    def resolve(self, detected: str) -> str:
        if detected in self.allowed:
            return detected
        # Hinglish maps to Hindi when the org serves Hindi but not romanized Hinglish.
        if detected == HINGLISH and HINDI in self.allowed:
            return HINDI
        return self.default


# Default: every supported language enabled, English fallback.
DEFAULT_POLICY = LanguagePolicy(allowed=frozenset(LANGUAGES), default=ENGLISH)
_ORG_POLICIES: dict[str, LanguagePolicy] = {}


def set_org_languages(org_id: str, allowed, *, default: str = ENGLISH) -> None:
    """Configure the active language set for an org."""
    _ORG_POLICIES[org_id] = LanguagePolicy(frozenset(allowed), default)


def org_policy(org_id: str) -> LanguagePolicy:
    return _ORG_POLICIES.get(org_id, DEFAULT_POLICY)


def active_languages(org_id: str) -> frozenset[str]:
    return org_policy(org_id).allowed


def resolve_language(detected: str, org_id: str) -> str:
    """Map a detected language to the language this org will actually reply in."""
    return org_policy(org_id).resolve(detected)
