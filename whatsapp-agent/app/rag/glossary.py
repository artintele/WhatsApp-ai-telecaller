"""Product-term glossary — keeps names consistent across ALL supported languages.

Brand and product names must not drift or get translated as the agent switches
between the org's languages. The glossary is injected into the compose prompt; terms
marked ``never_translate`` (brands, acronyms) render identically in every language,
and any language without a localized surface form falls back to the English form.

Phase: 1/5.
"""

from __future__ import annotations

# canonical -> per-language surface form. ``never_translate`` terms stay verbatim.
GLOSSARY: dict[str, dict] = {
    "Artintele": {"en": "Artintele", "hi": "Artintele", "hinglish": "Artintele", "never_translate": True},
    "demo": {"en": "demo", "hi": "डेमो", "hinglish": "demo"},
    "consultation": {"en": "consultation", "hi": "परामर्श", "hinglish": "consultation"},
    "course": {"en": "course", "hi": "कोर्स", "hinglish": "course"},
    "EMI": {"en": "EMI", "hi": "EMI", "hinglish": "EMI", "never_translate": True},
    "KYC": {"en": "KYC", "hi": "KYC", "hinglish": "KYC", "never_translate": True},
}


def protected_terms() -> list[str]:
    """Terms that must never be translated/altered (brand names, acronyms)."""
    return [canon for canon, v in GLOSSARY.items() if v.get("never_translate")]


def term(canonical: str, language: str) -> str:
    entry = GLOSSARY.get(canonical, {})
    return entry.get(language) or entry.get("en") or canonical


def glossary_prompt(language: str) -> str:
    """A compact instruction block listing the surface form to use per term."""
    lines = []
    for canon, entry in GLOSSARY.items():
        surface = entry.get(language) or entry.get("en") or canon
        if entry.get("never_translate"):
            lines.append(f"- {canon}: always write exactly '{surface}' (never translate)")
        else:
            lines.append(f"- {canon}: write '{surface}'")
    return "Use these exact product terms:\n" + "\n".join(lines)
