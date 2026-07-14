"""Sector packs (Part C of the multi-sector training prompt).

Per-sector starter config an org can apply: the intents/keywords the agent should
recognize, the signals that mark a HOT lead, the qualification questions to weave in,
a default call-to-action, and a sensible role_mode. Applying a pack seeds these onto
the org's business profile — the KB + catalog still define the actual domain facts, so
the same agent serves any sector.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SectorPack:
    key: str
    name: str
    role_mode: str
    cta: str
    keywords: list[str] = field(default_factory=list)
    hot_signals: list[str] = field(default_factory=list)
    qualification_questions: list[str] = field(default_factory=list)
    opener: str = ""    # the agent's first-turn greeting for this sector ({business_name})


SECTORS: dict[str, SectorPack] = {
    "schools": SectorPack(
        key="schools", name="Schools & colleges", role_mode="sales",
        cta="Book a campus visit or a counsellor call, or send the prospectus.",
        keywords=["admission", "fees", "syllabus", "board", "hostel", "transport", "cut-off",
                  "seats", "scholarship", "prospectus"],
        hot_signals=["admission open", "deadline", "how to apply", "visit"],
        qualification_questions=["Which class or course is this for?", "Which board do you prefer?",
                                 "Which area are you in?", "What's your budget range?",
                                 "When are you looking to start?"]),
    "training": SectorPack(
        key="training", name="Training institutes", role_mode="sales",
        cta="Book a free demo class or a counsellor call, or hold a seat.",
        keywords=["course", "batch", "fees", "emi", "placement", "certification", "demo class",
                  "duration", "online", "offline"],
        hot_signals=["next batch", "placement", "demo", "enroll"],
        qualification_questions=["What's your goal or target role?", "What's your current background?",
                                 "Do you prefer online or offline?", "What's your budget?",
                                 "When do you want to start?"]),
    "hospitals": SectorPack(
        key="hospitals", name="Hospitals & clinics", role_mode="receptionist",
        cta="Book or confirm an appointment and send a reminder.",
        keywords=["appointment", "doctor", "specialist", "opd", "timings", "charges",
                  "insurance", "cashless", "reports", "emergency"],
        hot_signals=["book today", "book tomorrow", "is the doctor available", "urgent"],
        qualification_questions=["Which department or specialist do you need?",
                                 "What date and time works for you?",
                                 "Are you a new or returning patient?", "Do you have insurance?"]),
    "wellness": SectorPack(
        key="wellness", name="Ayurveda / wellness / counselling", role_mode="receptionist",
        cta="Book a consultation or a callback.",
        keywords=["therapy", "session", "package", "consultation", "duration", "confidential",
                  "program", "home visit"],
        hot_signals=["book a session", "need help now"],
        qualification_questions=["What would you like help with (in general terms)?",
                                 "What time suits you?", "In-person or online?",
                                 "Is this your first session with us?"]),
    "realestate": SectorPack(
        key="realestate", name="Real estate brokers", role_mode="sales",
        cta="Book a site visit or share listings with a callback.",
        keywords=["property", "bhk", "budget", "location", "rent", "buy", "possession", "loan",
                  "site visit", "roi", "rera"],
        hot_signals=["site visit", "ready to move", "pre-approved", "budget"],
        qualification_questions=["Are you looking to buy or rent?", "What's your budget?",
                                 "Which area do you prefer?", "What's your timeline?",
                                 "Do you need financing?"]),
    "construction": SectorPack(
        key="construction", name="Construction companies", role_mode="sales",
        cta="Book a site assessment or an estimate call.",
        keywords=["project", "plot", "sq.ft", "package", "timeline", "estimate", "material",
                  "approvals", "turnkey"],
        hot_signals=["plot ready", "start date", "budget"],
        qualification_questions=["Is the plot ready?", "What's the scope of work?",
                                 "What's your budget?", "Which location?", "What's your timeline?"]),
    "hardware": SectorPack(
        key="hardware", name="Hardware / building suppliers", role_mode="sales",
        cta="Send a quote or confirm the order and delivery.",
        keywords=["stock", "price", "brand", "quantity", "delivery", "gst", "bulk", "quote",
                  "availability"],
        hot_signals=["bulk", "in stock", "deliver by", "repeat order"],
        qualification_questions=["Which items do you need?", "What quantity?",
                                 "Where should we deliver?", "By when do you need it?"]),
    "travel": SectorPack(
        key="travel", name="Travel agencies", role_mode="sales",
        cta="Send an itinerary and hold the booking, or arrange a callback.",
        keywords=["package", "itinerary", "flights", "hotel", "visa", "dates", "group",
                  "budget", "customize"],
        hot_signals=["fixed dates", "book", "best price", "group"],
        qualification_questions=["Which destination?", "What are your travel dates?",
                                 "How many travelers?", "What's your budget?",
                                 "What should the package include?"]),
    "itservices": SectorPack(
        key="itservices", name="IT services agencies", role_mode="sales",
        cta="Book a discovery call or send a proposal.",
        keywords=["project", "scope", "tech stack", "timeline", "quote", "maintenance", "demo",
                  "portfolio"],
        hot_signals=["proposal", "call", "scope", "budget"],
        qualification_questions=["What type of project is this?", "What's the scope?",
                                 "What's your budget?", "What's your timeline?",
                                 "Are you the decision-maker?"]),
    "restaurants": SectorPack(
        key="restaurants", name="Restaurants & hotels", role_mode="receptionist",
        cta="Confirm the reservation or booking and send a reminder.",
        keywords=["reservation", "table", "room", "availability", "menu", "rates", "event",
                  "banquet", "check-in", "offers"],
        hot_signals=["book", "specific date", "party size", "event"],
        qualification_questions=["What date and time?", "How many guests or nights?",
                                 "Is this for a special occasion?", "Any preferences?"]),
    "resorts": SectorPack(
        key="resorts", name="Resorts", role_mode="receptionist",
        cta="Hold the booking or send the package with a callback.",
        keywords=["stay", "package", "tariff", "amenities", "activities", "group", "wedding",
                  "season", "offers"],
        hot_signals=["dates", "book", "wedding", "group"],
        qualification_questions=["What are your dates?", "How many rooms or guests?",
                                 "Which package interests you?", "What's your budget?"]),
    "generic": SectorPack(
        key="generic", name="Generic (any sector)", role_mode="sales",
        cta="Book, arrange a callback, or send details.",
        keywords=[],
        hot_signals=["book", "buy", "now", "today", "urgent"],
        qualification_questions=["What do you need help with?", "What's your budget or timeline?",
                                 "When would you like to proceed?"]),
}


# First-turn greeting per sector (filled with {business_name} at render time). Voice stays
# emoji-free; WhatsApp uses at most one. Set onto each pack below.
_OPENERS = {
    "schools": "Welcome to {business_name}! Are you looking into admissions, fees, or courses "
               "for the coming year?",
    "training": "Hi, welcome to {business_name}! Which course or skill are you looking to get "
                "started with?",
    "hospitals": "Thank you for contacting {business_name}. Would you like to book an "
                 "appointment or check a doctor's availability?",
    "wellness": "Welcome to {business_name} 🌿 — we're here to help. Would you like to book a "
                "confidential session or learn more about our therapies?",
    "realestate": "Hi! {business_name} here — are you looking to buy, rent, or sell? I can help "
                  "you find the right fit.",
    "construction": "Welcome to {business_name}! Are you planning a new construction or looking "
                    "for an estimate?",
    "hardware": "Hi, {business_name} here — what items are you looking for? I can check stock and "
                "share a quote.",
    "travel": "Hi! ✈️ Welcome to {business_name} — where are you planning to travel, and for "
              "which dates?",
    "itservices": "Hi, thanks for reaching {business_name}! Could you tell me a bit about the "
                  "project you have in mind?",
    "restaurants": "Welcome to {business_name}! Would you like to make a reservation or check "
                   "availability?",
    "resorts": "Hi! 🌴 Welcome to {business_name} — planning a getaway? Tell me your dates and "
               "number of guests.",
    "generic": "Hi! 👋 Thanks for reaching {business_name}. How can I help you today?",
}
for _key, _opener in _OPENERS.items():
    SECTORS[_key].opener = _opener


def apply_sector(profiles: dict, org_id: str, pack: SectorPack) -> dict:
    """Seed the sector pack onto the org's business profile (keeps name/details/policies/
    hours; overwrites qualification questions, role_mode, sector, cta, keywords, opener)."""
    profile = dict(profiles.get(org_id, {}))
    profile.update({
        "role_mode": pack.role_mode,
        "qualification_questions": list(pack.qualification_questions),
        "sector": pack.key,
        "cta": pack.cta,
        "keywords": list(pack.keywords),
        "opener": pack.opener,
    })
    profiles[org_id] = profile
    return profile
