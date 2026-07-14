"""Opening lines — the agent's first turn, by channel and sector.

Formula: identify the business → (disclose AI if asked) → invite the need, in the
customer's language, warm and brief. Channel openers are sector-neutral; the sector
opener (on each SectorPack) specializes the WhatsApp/voice greeting per industry.
Voice openers stay emoji-free; WhatsApp uses at most one.
"""

from __future__ import annotations

# Sector-neutral channel variants. {business_name} / {name} are filled per org/contact.
CHANNEL_OPENERS: dict[str, str] = {
    "inbound_call": "Thank you for calling {business_name}, this is your assistant — "
                    "how can I help you today?",
    "whatsapp_inbound": "Hi! 👋 Thanks for messaging {business_name}. How can I help you today?",
    "outbound_cold": "Hi, this is {business_name} — you'd shown interest in us recently. "
                     "Is now a good time for a quick question?",
    "outbound_existing": "Hi {name}, it's {business_name} — good to reconnect! Wanted to "
                         "quickly help you with something.",
    "missed_call": "Hi, {business_name} here returning your call — how can I assist?",
    "are_you_a_bot": "Yes, I'm {business_name}'s AI assistant — and I can connect you to a "
                     "person any time you'd like.",
}


def render(template: str, *, business_name: str | None, name: str | None = None) -> str:
    """Fill {business_name} / {name} placeholders (safe — no str.format, so stray braces
    or emoji never raise)."""
    return (template or "").replace("{business_name}", business_name or "our business") \
                           .replace("{name}", name or "there")


def channel_openers(*, business_name: str | None, name: str | None = None) -> dict[str, str]:
    """All channel openers rendered for an org (and optionally a known contact name)."""
    return {key: render(tpl, business_name=business_name, name=name)
            for key, tpl in CHANNEL_OPENERS.items()}
