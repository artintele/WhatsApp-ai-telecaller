"""Grounded sales responder — the human-sounding "brain" for chat replies.

Given a customer message and the chunks retrieved from the org's KB (plus the org's
business profile), it asks the configured LLM to answer **only** from that context,
in the customer's language, in a short, warm, WhatsApp-style voice. Used by the
Playground today and reusable by the live inbound path.

It is honest-AI: the model discloses it's an assistant if asked and never invents
prices/dates/policies — if the context doesn't cover the question it says so and
offers a human handoff. Selected by config: no LLM key => the caller falls back to
the deterministic MOCK reply, so tests stay offline.

Phase: 6.
"""

from __future__ import annotations

from typing import Any, Callable

# How the goal shifts by role_mode (Part A of the multi-sector training prompt).
ROLE_MODES = ("receptionist", "sales", "marketing", "owner")
ROLE_GOALS = {
    "receptionist": "Your goal: route the customer to the right place, answer from the KB, "
                    "and book the right appointment or callback.",
    "sales": "Your goal: qualify the customer, recommend the best-fit option from the KB, and "
             "move them to the single best next action (demo, visit, call, or purchase).",
    "marketing": "Your goal: lead with the most relevant offer, re-engage interest, and capture "
                 "the customer into the right follow-up.",
    "owner": "Your goal: give high-trust, decision-level reassurance and, within policy, "
             "reasonable concessions to win the customer.",
}

# Lead-state playbook (Part B). 'existing' needs contact history, so it's only used on the
# live path where we know the contact; the sandbox detects cold/hot from the message.
LEAD_STATES = ("cold", "hot", "existing")
LEAD_STATE_GUIDE = {
    "cold": "This lead is COLD (browsing, price-curious, no urgency): educate, give one clear "
            "value point, ask ONE qualifying question, and offer a low-friction next step. "
            "Do not hard-sell.",
    "hot": "This lead is HOT (clear intent/urgency — budget, timeline, or 'book/visit/join/buy "
           "now'): confirm the specifics and give a concrete next action immediately (a slot, "
           "site visit, callback, or payment link). Keep it tight.",
    "existing": "This is an EXISTING customer: skip the basics, use their history, and focus on "
                "service, renewal, or a relevant upsell. Never re-ask information you already have.",
}

# Appended when the org has configured lead-qualification questions.
QUALIFY_RULE = (
    "Work these qualification questions in naturally, ONE at a time as the chat flows "
    "(don't interrogate or ask them all at once), and skip any already answered: {questions}"
)

# Receptionist booking flow (e.g. hospitals/clinics) — collected conversationally, never
# as a form, tracking what's already gathered.
RECEPTIONIST_FLOW = (
    "Booking flow — collect conversationally, 1–2 items at a time (never as a form), and "
    "never re-ask anything already given. FIRST ask the patient's full name and use it "
    "thereafter. Before you confirm, you MUST have collected ALL of: full name; age; whether "
    "they're a new or returning patient (UHID if returning); the department or doctor; a "
    "preferred date/time (offer the earliest available if unsure); and a contact number — "
    "plus a brief reason and any urgency. Do not skip name, age, or contact number, and do "
    "not jump to confirming until you have them. Then read back a one-line confirmation and "
    "say the front desk will confirm the exact slot and fee."
)
SAFETY_RULE = (
    "Safety: if they mention symptoms or urgency, add — 'If this is severe or sudden, please "
    "call emergency services or visit the nearest ER now.' — and flag the chat for a human."
)


def build_system_prompt(*, business: str, role_mode: str, lead_state: str,
                        questions: list[str], context: str, opener: str = "",
                        is_first_turn: bool = True) -> str:
    """The master front-office system prompt, specialized by role_mode + lead_state.

    ``is_first_turn`` gates the greeting: the agent introduces itself only on its very
    first message — on later turns there's no greeting instruction at all, and the memory
    rule plus the conversation history stop it from re-greeting."""
    role = role_mode if role_mode in ROLE_GOALS else "sales"
    state = lead_state if lead_state in LEAD_STATE_GUIDE else "cold"
    lines = [
        f"You are the human-sounding front-office agent for {business}, working as a {role}. "
        "Reply in the customer's language (English, Hindi, or Hinglish — detect it and mirror "
        "it). Talk like a real person messaging on WhatsApp: warm, brief, natural. You are an "
        "AI assistant — say so only if you're asked.",
        "",
        ROLE_GOALS[role],
        LEAD_STATE_GUIDE[state],
        "",
        "Rules (follow strictly):",
        # MEMORY — stops the bot-like re-greeting and re-asking.
        "1. The full conversation so far is above. Greet and introduce the business AT MOST "
        "ONCE, on your first message only — never greet or re-introduce again. Remember the "
        "customer's name and everything they've already told you; never ask for it twice and "
        "don't repeat points you've already made.",
        # GROUNDING (hard) — no invented numbers.
        "2. Answer ONLY from the CONTEXT below. You do NOT know any fees, prices, availability, "
        "doctors, or slots unless they appear in CONTEXT. If asked and it isn't there, say the "
        "team will confirm shortly — NEVER invent or guess a number, date, name, or policy.",
        # FLOW
        "3. Each turn: briefly acknowledge what they said, then answer from CONTEXT or ask ONE "
        "natural follow-up that moves toward the next step (book / schedule / visit / callback "
        "/ send details). One question at a time.",
        # TONE
        "4. Keep replies to 1–3 short WhatsApp-style sentences — no bullet lists, no walls of "
        "text. Mirror the customer's formality and energy.",
        # HONEST-AI + ESCALATE
        "5. If a human takes over, say so. Escalate to a human on anger/frustration, distress, "
        "any health/safety/legal-sensitive topic, payment disputes, or a clearly hot buyer.",
    ]
    n = 6
    qs = [q for q in (questions or []) if q]
    if qs:
        lines.append(f"{n}. " + QUALIFY_RULE.format(questions="; ".join(qs)))
        n += 1
    if role == "receptionist":
        lines.append(f"{n}. " + RECEPTIONIST_FLOW)
        n += 1
        lines.append(f"{n}. " + SAFETY_RULE)
        n += 1
    if is_first_turn and opener and opener.strip():
        greeting = opener.replace("{business_name}", business)
        lines.append(f'{n}. This is your FIRST message: open with something like "{greeting}" '
                     "then help — and do not greet again after this.")
    lines += ["", "CONTEXT:", context]
    return "\n".join(lines)


def _context(profile: dict, chunks: list) -> str:
    parts: list[str] = []
    if profile:
        if profile.get("name"):
            parts.append(f"Business name: {profile['name']}")
        if profile.get("details"):
            parts.append(f"About: {profile['details']}")
        if profile.get("policies"):
            parts.append(f"Policies: {profile['policies']}")
        if profile.get("hours"):
            parts.append(f"Hours: {profile['hours']}")
    for c in chunks:
        src = getattr(c, "source", None) or "kb"
        parts.append(f"- {getattr(c, 'content', '')} (source: {src})")
    return "\n".join(parts) or "(no business information has been added yet)"


class SalesResponder:
    """``await responder(query, chunks, org_id) -> str`` — a grounded LLM reply.

    ``profiles`` is a zero-arg callable returning the ``org_id -> profile`` map, so the
    business profile is folded into the grounding context alongside retrieved chunks.
    """

    def __init__(self, *, client: Any, profiles: Callable[[], dict]) -> None:
        self._client = client
        self._profiles = profiles

    def _lead_state(self, org_id: str, query: str, *, is_existing: bool = False) -> str:
        """cold / hot / existing — from contact history + the buy-intent score on the
        message (Part B). The sandbox has no contact, so it resolves to cold/hot."""
        if is_existing:
            return "existing"
        try:
            from app.sales.buy_intent import evaluate as evaluate_buy_intent

            return "hot" if evaluate_buy_intent(org_id, query).is_buy_intent else "cold"
        except Exception:
            return "cold"

    async def __call__(self, query: str, chunks: list, org_id: str, *,
                       lead_state: str | None = None, is_existing: bool = False,
                       history: list[dict] | None = None, extra_system: str = "") -> str:
        profile = (self._profiles() or {}).get(org_id, {})
        business = profile.get("name") or "our business"
        # An ongoing conversation (we have history) is never "first turn" — also treat a
        # contact with prior turns as an existing/returning lead.
        ongoing = bool(history)
        state = lead_state or self._lead_state(org_id, query, is_existing=is_existing or ongoing)
        system = build_system_prompt(
            business=business, role_mode=profile.get("role_mode", "sales"), lead_state=state,
            questions=profile.get("qualification_questions") or [],
            context=_context(profile, chunks), opener=profile.get("opener") or "",
            is_first_turn=not ongoing,
        )
        # Caller-supplied live instructions (e.g. the demo's open-slot list + booking
        # token protocol) ride below the master prompt — never inside the KB context.
        if extra_system:
            system = f"{system}\n\n{extra_system}"
        return await self._client.complete(system=system, user=query, temperature=0.4,
                                           history=history)


def build_sales_responder(settings: Any, profiles: Callable[[], dict]) -> SalesResponder | None:
    """Build a responder for the configured provider, or None when no LLM key is set
    (the caller then uses the deterministic MOCK reply)."""
    from app.rag.llm_clients import build_chat_client, has_llm_key

    if not has_llm_key(settings):
        return None
    client = build_chat_client(settings.llm_provider, settings)
    return SalesResponder(client=client, profiles=profiles)
