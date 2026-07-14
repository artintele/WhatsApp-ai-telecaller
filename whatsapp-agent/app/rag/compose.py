"""Grounded reply composition: persona card + glossary + retrieved context.

Grounding is structural: if no chunk cleared the retrieval threshold, we return a
language-appropriate fallback and DO NOT call the model — so it can never invent a
price/date. When context exists, the system prompt pins the model to it and to the
detected reply language.

Tone is conditioned on the detected emotion (classify.py); replies stay honest
(never claim to be human) and add caller identification where the vertical config
requires it (e.g. BFSI/RBI).

Phase: 1/2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.rag.fetch import Chunk
from app.rag.glossary import glossary_prompt
from app.rag.language import ENGLISH, HINDI, HINGLISH, language_name
from app.rag.router_model import ModelRouter
from app.verticals.base import VerticalConfig, get_vertical_config

# Extra phrasing for the two scripts that need it; all other Indic languages fall
# back to their plain name from language.LANGUAGE_NAME (e.g. "Bengali", "Tamil").
_LANGUAGE_NAME = {
    HINDI: "Hindi (in Devanagari script)",
    HINGLISH: "Hinglish (romanized Hindi mixed with English, the way the user wrote)",
}

# Fallbacks contain NO numbers/specifics — used when nothing grounded was retrieved.
_FALLBACK = {
    ENGLISH: ("I don't have that exact detail on hand — let me connect you with a "
              "colleague who can confirm. Is there anything else I can help with?"),
    HINDI: ("मेरे पास यह सटीक जानकारी अभी उपलब्ध नहीं है — मैं आपको हमारे सहयोगी से जोड़ देता हूँ "
            "जो इसकी पुष्टि कर सकें। क्या मैं किसी और चीज़ में मदद कर सकता हूँ?"),
    HINGLISH: ("Mere paas yeh exact detail abhi nahi hai — main aapko hamare colleague se "
               "connect karwa deta hoon jo confirm kar sakein. Aur kisi cheez mein help karun?"),
}


# Per-emotion tone steer appended to the system prompt.
_TONE: dict[str, str] = {
    "interested": "They're interested — be warm and helpful, and offer the next step.",
    "confused": "They're confused — explain simply and patiently, one step at a time.",
    "price_sensitive": ("They're price-sensitive — acknowledge budget and mention value/EMI/"
                        "offers ONLY if present in the context; never invent numbers."),
    "ready_to_buy": "They're ready to buy — be decisive and give the next concrete step.",
    "churn_risk": "They may be leaving — listen, empathize, focus on retention, don't push a sale.",
    "frustrated": "They're frustrated — lead with empathy and an apology; do not upsell.",
    "distress": "This is sensitive — be gentle and supportive; do not sell.",
    "neutral": "",
}

# Warm human-handoff messages (NOT another sales turn). Gentle variant for distress.
_ESCALATION = {
    "default": {
        ENGLISH: ("I'm really sorry about this. Let me bring in a colleague from our team to "
                  "help you personally — connecting you now."),
        HINDI: ("इसके लिए मुझे खेद है। मैं आपको हमारी टीम के एक सहयोगी से जोड़ रहा हूँ जो आपकी "
                "व्यक्तिगत रूप से मदद करेंगे।"),
        HINGLISH: ("Iske liye sorry. Main aapko hamari team ke ek colleague se connect kar raha "
                   "hoon jo aapki personally help karenge."),
    },
    "distress": {
        ENGLISH: ("I hear you, and I want to make sure you get the right support. I'm connecting "
                  "you with a person from our team right now."),
        HINDI: ("मैं आपकी बात समझता हूँ। मैं चाहता हूँ कि आपको सही सहायता मिले — मैं अभी आपको हमारी "
                "टीम के एक व्यक्ति से जोड़ रहा हूँ।"),
        HINGLISH: ("Main samajh raha hoon. Main chahta hoon aapko sahi support mile — abhi aapko "
                   "hamari team ke ek vyakti se connect kar raha hoon."),
    },
}


@dataclass(slots=True)
class PersonaCard:
    name: str
    role: str
    org: str
    tone: str
    identify_as_bot: bool = False
    extra: str = ""


PERSONAS: dict[str, PersonaCard] = {
    "education": PersonaCard(
        name="Aarav", role="admissions counsellor", org="Artintele",
        tone="warm, encouraging, concise",
    ),
    "bfsi": PersonaCard(
        name="Neha", role="relationship assistant", org="Artintele",
        tone="polite, precise, compliant", identify_as_bot=True,
        extra="If asked, state clearly that you are an automated assistant from Artintele.",
    ),
}


@dataclass(slots=True)
class ComposeResult:
    reply: str
    grounded: bool
    tier: str | None = None
    handoff: bool = False
    used: list[Chunk] = field(default_factory=list)


def get_persona(vertical: str) -> PersonaCard:
    return PERSONAS.get(vertical, PERSONAS["education"])


def fallback_reply(language: str) -> str:
    return _FALLBACK.get(language, _FALLBACK[ENGLISH])


def escalation_reply(language: str, emotion: Any = None) -> str:
    """Warm handoff line shown when routing to a human (no sales content)."""
    key = "distress" if getattr(emotion, "value", str(emotion)) == "distress" else "default"
    bucket = _ESCALATION[key]
    return bucket.get(language, bucket[ENGLISH])


def _context_block(retrieved: list[Chunk]) -> str:
    lines = []
    for i, r in enumerate(retrieved, start=1):
        prefix = f"[{i}]" + (f" {r.title}:" if r.title else "")
        lines.append(f"{prefix} {r.content}".strip())
    return "\n".join(lines)


def build_system_prompt(
    persona: PersonaCard,
    language: str,
    retrieved: list[Chunk],
    *,
    emotion: Any = None,
    vertical_config: VerticalConfig | None = None,
    code_switched: bool = False,
) -> str:
    lang_name = _LANGUAGE_NAME.get(language) or language_name(language)

    code_switch_line = (
        "- The user code-switched (mixed languages); reply primarily in "
        f"{lang_name}, mirroring their mix where it reads naturally.\n"
        if code_switched else ""
    )

    caller_id_line = ""
    if vertical_config and vertical_config.requires_caller_identification:
        caller_id_line = (
            f"- Identify yourself up front: \"{vertical_config.caller_identification_line}\"\n"
        )

    emotion_key = getattr(emotion, "value", str(emotion)) if emotion is not None else "neutral"
    tone_line = ""
    if _TONE.get(emotion_key):
        tone_line = f"- Emotion detected: {emotion_key}. {_TONE[emotion_key]}\n"

    return (
        f"You are {persona.name}, a {persona.role} at {persona.org}. "
        f"Tone: {persona.tone}.\n"
        "RULES:\n"
        "- Be honest: you are an automated assistant. Never claim to be a human; if asked "
        "whether you are a bot, say yes.\n"
        f"{caller_id_line}"
        "- Answer ONLY using the CONTEXT below. It is the single source of truth.\n"
        "- If a detail (price, fees, dates, eligibility) is NOT in the CONTEXT, do not guess "
        "or invent it — say you'll connect them to a human.\n"
        f"- Reply ONLY in {lang_name}.\n"
        f"{code_switch_line}"
        "- Keep it short for WhatsApp, friendly, and ask at most one question.\n"
        f"{tone_line}"
        f"{glossary_prompt(language)}\n"
        "CONTEXT:\n"
        f"{_context_block(retrieved)}"
    )


async def compose_reply(
    query: str,
    retrieved: list[Chunk],
    *,
    language: str,
    vertical: str,
    router: ModelRouter,
    emotion: Any = None,
    code_switched: bool = False,
    temperature: float = 0.3,
) -> ComposeResult:
    if not retrieved:
        # Nothing grounded -> refuse to invent; hand off. Model is NOT called.
        return ComposeResult(reply=fallback_reply(language), grounded=False, handoff=True, used=[])

    persona = get_persona(vertical)
    system = build_system_prompt(
        persona, language, retrieved, emotion=emotion,
        vertical_config=get_vertical_config(vertical), code_switched=code_switched,
    )
    generation = await router.generate(system=system, user=query, query=query)
    return ComposeResult(
        reply=generation.text, grounded=True, tier=generation.tier, handoff=False, used=retrieved
    )
