"""Two-phone demo backend: a client phone and a doctor phone share one calendar.

Powers the standalone /demo page and the console's Live Simulation tab. State is
in-memory and module-level, keyed to the demo org. Reads are open; mutations are
guarded by the shared X-Demo-Key header (see ``require_demo_key``) — the demo page
and the voice telecaller have no operator session.

The client chat runs on the SAME brain as the app (PlaygroundService -> grounded
SalesResponder over the org profile + KB); the demo only appends live slot context
plus the hidden [BOOK: …] token protocol, then post-processes the token so a chat
confirmation goes through the same hard slot-lock as a voice booking.
"""

from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, HTMLResponse

from app.api.deps import get_business_profiles, get_playground, get_repo, require_demo_key
from app.appointments.store import get_appointment_store
from app.core.config import get_settings

router = APIRouter(tags=["demo"])        # mounted under /api
page_router = APIRouter(tags=["demo"])   # mounted at the root — serves /demo
_log = structlog.get_logger(__name__)

DOCTOR_PHONE = "+918888888888"

# Same graceful line the Playground shows on a transient provider blip.
_TRANSIENT_REPLY = "I'm having a brief connection hiccup — could you send that again in a moment?"

# --- in-memory demo state (one demo org per process) --------------------------

_lock = threading.Lock()
_msg_seq = 0
_client_phone: str | None = None  # lazily seeded from DEMO_CLIENT_PHONE; settable via /config
_client_thread: list[dict] = []
_doctor_thread: list[dict] = []
_handover = False  # angry client → a human receptionist owns the thread; AI stays silent


def _org() -> str:
    """The demo runs on the operator's tenant (org-demo by default) so the org
    profile, KB, and console all line up."""
    s = get_settings()
    return s.operator_org_id or s.default_org_id


def _client_phone_value() -> str:
    global _client_phone
    if _client_phone is None:
        _client_phone = get_settings().demo_client_phone
    return _client_phone


def _append(thread: list[dict], who: str, text: str) -> dict:
    global _msg_seq
    with _lock:
        _msg_seq += 1
        entry = {"id": f"dm-{_msg_seq}", "who": who, "text": text,
                 "ts": datetime.now(timezone.utc).isoformat()}
        thread.append(entry)
    return entry


def _profile() -> dict:
    return (get_business_profiles() or {}).get(_org(), {}) or {}


def _location(profile: dict) -> str:
    locs = profile.get("locations") or []
    first = (locs[0] or {}) if isinstance(locs, list) and locs else {}
    return first.get("address") or first.get("label") or ""


def _same_phone(a: str | None, b: str | None) -> bool:
    # Digits-only compare so '+9199…' and '9199…' are one phone (mirrors the repo).
    return bool(a and b) and re.sub(r"\D", "", a) == re.sub(r"\D", "", b)


# --- booking fan-out (shared with /api/appointments/book) ---------------------

def notify_booking(org_id: str, *, slot: str, phone: str, name: str | None, via: str,
                   doctor: dict | None = None) -> None:
    """Mirror a successful booking into the demo threads: the demo client phone gets
    a confirmation, the doctor phone gets a notification. A booking from any OTHER
    phone (e.g. a voice caller who isn't the demo client) only notifies the doctor,
    naming the caller's number."""
    profile = _profile()
    business = profile.get("name") or "our team"
    location = _location(profile)
    who = name or phone
    if _same_phone(phone, _client_phone_value()):
        confirm = f"Your appointment with {business} is confirmed for {slot}."
        if location:
            confirm += f" Location: {location}."
        _append(_client_thread, "business", confirm)
    _append(_doctor_thread, "system",
            f"New appointment via {via}: {slot} — {who} ({phone}).")
    _enroll_confirm_sequence(org_id, phone=phone, name=name, slot=slot)
    _run_appointment_playbook(org_id, phone=phone, name=name, slot=slot, doctor=doctor)


def _slot_to_iso(slot: str) -> str | None:
    """Parse a 'YYYY-MM-DD HH:MM' slot into an ISO timestamp for playbook anchoring."""
    try:
        return datetime.strptime(slot, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).isoformat()
    except (ValueError, TypeError):
        return None


def _run_appointment_playbook(org_id: str, *, phone: str, name: str | None, slot: str,
                              doctor: dict | None) -> None:
    """Fire the 'appointment_booked' playbook: coordinated follow-ups for the patient
    AND the assigned doctor, anchored to the appointment time. Best-effort — a failure
    here (no playbook authored, no doctor set) must never fail the booking."""
    try:
        s = get_settings()
        doctor = doctor or {"name": s.demo_doctor_name, "phone": s.demo_doctor_phone}
        parties = [{"role": "patient", "label": name or phone, "wa_id": phone}]
        if doctor.get("phone"):
            parties.append({"role": "doctor", "label": doctor.get("name") or "Doctor",
                            "wa_id": doctor["phone"]})
        get_repo().run_playbook(org_id, trigger_event="appointment_booked",
                                parties=parties, anchor_at=_slot_to_iso(slot))
    except Exception:
        pass


def _enroll_confirm_sequence(org_id: str, *, phone: str, name: str | None, slot: str) -> None:
    """Best-effort: start the org's 'appointment_confirm' sequence anchored on the
    slot (so T-24h/T-2h reminders key off the appointment). The MOCK seed ships no
    sequence under that key, so this no-ops until an operator creates one — and a
    failure here must never fail the booking."""
    try:
        repo = get_repo()
        resolved = repo.resolve_contact_conversation(org_id, phone, name=name)
        if resolved:
            repo.enroll_contact(org_id, resolved["contact_id"], "appointment_confirm",
                                anchor_at=slot)
    except Exception:
        pass


# --- anger / frustration → hand the client to a human --------------------------
# Deterministic on purpose: an upset customer must never depend on an LLM call.

_ANGRY_RE = re.compile(
    r"\b(angry|furious|frustrat\w*|ridiculous|nonsense|pathetic|useless|worst|"
    r"horrible|terrible|stupid|idiot\w*|bloody|damn|wtf|sue|complain\w*|"
    r"manager|supervisor|real person|talk to (?:a )?(?:person|human)|human being|"
    r"not helping|fed up|waste of (?:my )?time|third class|bakwas|ghatiya|"
    r"बकवास|घटिया|बेकार|शिकायत|गुस्सा)\b", re.I)


def looks_angry(text: str) -> bool:
    t = (text or "").strip()
    if _ANGRY_RE.search(t):
        return True
    if t.count("!!") >= 1 or t.count("!") >= 3:
        return True
    letters = [c for c in t if c.isalpha()]
    return len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) > 0.7


_HANDOVER_LINE = (
    "We're really sorry for the trouble. I'm connecting you with our front-desk "
    "team right away — a colleague will continue this chat personally."
)


# --- doctor updates: delays and unavailability ---------------------------------
# The doctor's phone is a control channel: "stuck in traffic, 30 min late" fans a
# courteous delay notice out to every booked client; "not available tomorrow 3pm"
# blocks that slot, cancels + notifies whoever held it, and logs it for the
# hospital. Deterministic regex parsing — a doctor's ops message must never
# depend on an LLM being up.

_DELAY_WORDS = re.compile(r"\b(?:delay(?:ed)?|late|stuck in traffic|running behind|held up)\b", re.I)
_DELAY_MIN = re.compile(r"(\d+)\s*(?:min(?:ute)?s?|mins)\b", re.I)
_DELAY_HOUR = re.compile(r"(?:(\d+)|an?)\s*(?:hour|hr)s?\b", re.I)
_HALF_HOUR = re.compile(r"half\s+an?\s+hour", re.I)
_UNAVAILABLE_WORDS = re.compile(
    r"\b(?:not\s+(?:be\s+)?available|won'?t\s+be\s+(?:available|in|there)|"
    r"can'?t\s+(?:make|come|take)|unavailable|not\s+coming|cancel\s+(?:my|the)|skip)\b", re.I)
_SLOT_EXPLICIT = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")
_TIME_HINT = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\bat\s+(\d{1,2})(?::(\d{2}))?\b", re.I)


def parse_doctor_update(text: str) -> dict:
    """Classify a doctor message: {"kind": "unavailable", "slot"|"hour", "day_offset"}
    or {"kind": "delay", "minutes"} or {"kind": None}. Unavailability wins when both
    read (e.g. "can't come, running late")."""
    t = text or ""
    if _UNAVAILABLE_WORDS.search(t):
        explicit = _SLOT_EXPLICIT.search(t)
        if explicit:
            return {"kind": "unavailable", "slot": explicit.group(0)}
        m = _TIME_HINT.search(t)
        if m:
            hour = int(m.group(1) or m.group(4))
            ampm = (m.group(3) or "").lower()
            if ampm == "pm" and hour != 12:
                hour += 12
            if ampm == "am" and hour == 12:
                hour = 0
            if not ampm and hour < 10:  # "at 3" at a 10:00-17:00 clinic means 3pm
                hour += 12
            day_offset = 1 if re.search(r"\btomorrow\b", t, re.I) else (
                0 if re.search(r"\btoday\b", t, re.I) else None)
            return {"kind": "unavailable", "hour": hour, "day_offset": day_offset}
        return {"kind": "unavailable"}  # no time given — we'll ask
    if _DELAY_WORDS.search(t):
        minutes = 30  # "delayed by some time" — a sane default the doctor can override
        if _HALF_HOUR.search(t):
            minutes = 30
        elif (m := _DELAY_MIN.search(t)):
            minutes = int(m.group(1))
        elif (m := _DELAY_HOUR.search(t)):
            minutes = int(m.group(1) or 1) * 60
        return {"kind": "delay", "minutes": minutes}
    return {"kind": None}


def _resolve_hour_to_slot(org_id: str, hour: int, day_offset: int | None) -> str | None:
    """Map "3pm (tomorrow?)" onto the concrete grid slot — bookings first (that's
    what the doctor means), else the open grid; nearest upcoming day when no day
    was said."""
    store = get_appointment_store()
    hh = f"{hour:02d}:00"
    candidates = [b["slot"] for b in store.bookings(org_id)] + store.list_open(org_id, limit=56)
    if day_offset is not None:
        day = (datetime.now() + timedelta(days=day_offset)).strftime("%Y-%m-%d")
        want = f"{day} {hh}"
        return want if want in candidates else None
    matches = sorted(s for s in candidates if s.endswith(hh))
    return matches[0] if matches else None


def _dispatch_delay_notices(org_id: str, minutes: int) -> str:
    """A courteous, well-formed delay notice to every booked client."""
    business = _profile().get("name") or "our clinic"
    store = get_appointment_store()
    booked = store.bookings(org_id)
    if not booked:
        return "No booked appointments right now — nobody to notify."
    others = []
    for b in booked:
        who = b["name"] or "there"
        notice = (
            f"Hello {who}, this is {business}. A quick update regarding your "
            f"appointment on {b['slot']}: the doctor has been delayed and will be "
            f"available roughly {minutes} minutes later than scheduled. Your "
            f"appointment still stands — we're sorry for the inconvenience and "
            f"thank you for your patience."
        )
        if _same_phone(b["phone"], _client_phone_value()):
            _append(_client_thread, "business", notice)
        else:
            others.append(f"{b['name'] or b['phone']} ({b['phone']})")
    summary = f"Delay notice (~{minutes} min) sent to {len(booked)} client(s)"
    if others:
        summary += " — including " + ", ".join(others)
    return summary + "."


def _handle_unavailable(org_id: str, slot: str) -> str:
    """Worst case: block the slot, cancel + notify whoever held it, log for the
    hospital. The slot leaves the open grid so nobody else can book it."""
    business = _profile().get("name") or "our clinic"
    store = get_appointment_store()
    res = store.block(org_id, slot)
    if not res["ok"]:
        return f"Couldn't mark {slot} unavailable — that's not a valid future slot."
    cancelled = res["cancelled"]
    if not cancelled:
        return f"{slot} is now marked unavailable. No booking was held there."
    who = cancelled["name"] or "there"
    alts = store.list_open(org_id, limit=3)
    notice = (
        f"Hello {who}, this is {business}. We're very sorry — the doctor will not "
        f"be available for your appointment on {slot}, so it has been cancelled. "
        f"The nearest available slots are: {', '.join(alts) or 'to be announced'}. "
        f"Reply here or call us and we'll rebook you on priority."
    )
    if _same_phone(cancelled["phone"], _client_phone_value()):
        _append(_client_thread, "business", notice)
    return (f"{slot} marked unavailable. Booking of {cancelled['name'] or 'customer'} "
            f"({cancelled['phone']}) was cancelled and the customer has been notified "
            f"with rebooking options.")


async def _doctor_chat_reply(org_id: str, text: str) -> str:
    """Conversational AI for the doctor's own thread — a coordinator, not a
    salesperson: schedule questions, booking counts, acknowledgements."""
    store = get_appointment_store()
    booked = store.bookings(org_id)
    schedule = "; ".join(
        f"{b['slot']} — {b['name'] or b['phone']} (via {b['via']})" for b in booked
    ) or "no appointments booked yet"
    extra = (
        "You are talking to YOUR OWN DOCTOR on the hospital's internal WhatsApp — "
        "not a customer. Be a crisp, warm front-office coordinator: acknowledge, "
        "answer about the schedule, never sell, never book slots here, 1-2 short "
        f"sentences. Current bookings: {schedule}. Open slots: "
        + (", ".join(store.list_open(org_id, limit=6)) or "none")
        + ". If the doctor wants to announce a delay or unavailability, tell them "
        "to say it with a time (e.g. 'delayed by 30 minutes' or 'not available "
        "tomorrow at 3 pm') and it will be handled automatically."
    )
    try:
        with _lock:
            prior = list(_doctor_thread)
        history = [
            {"role": "user" if m["who"] == "doctor" else "assistant", "content": m["text"]}
            for m in prior if m["who"] in ("doctor", "business") and m["text"]
        ]
        res = await get_playground().chat(org_id=org_id, text=text,
                                          history=history[-10:], extra_system=extra)
        return res.reply
    except Exception as exc:  # the doctor channel must always answer something
        _log.warning("demo_doctor_chat_failed", org_id=org_id, error=str(exc))
        return "Noted, doctor — I've logged this for the front desk."


def handle_doctor_update(org_id: str, text: str) -> str | None:
    """Act on a doctor message; returns the system summary posted back to the
    doctor thread (None when the message wasn't an ops update)."""
    intent = parse_doctor_update(text)
    if intent["kind"] == "delay":
        return _dispatch_delay_notices(org_id, intent["minutes"])
    if intent["kind"] == "unavailable":
        slot = intent.get("slot") or (
            _resolve_hour_to_slot(org_id, intent["hour"], intent.get("day_offset"))
            if "hour" in intent else None)
        if not slot:
            return ("Which time should I close? Please include it, e.g. "
                    "\"not available tomorrow at 3 pm\".")
        return _handle_unavailable(org_id, slot)
    return None


# --- the hidden booking token the model appends on a confirmed slot -----------

_BOOK_RE = re.compile(r"\[BOOK:\s*(\d{4}-\d{2}-\d{2}\s\d{2}:\d{2})\s*(?:\|\s*([^\]]*))?\]")


def extract_book_token(text: str) -> tuple[str, str | None, str | None]:
    """Strip the hidden ``[BOOK: slot | name]`` token from a model reply.
    Returns (visible_text, slot, name); slot/name are None when absent."""
    match = _BOOK_RE.search(text or "")
    if not match:
        return (text or "").strip(), None, None
    visible = _BOOK_RE.sub("", text).strip()
    name = (match.group(2) or "").strip() or None
    return visible, match.group(1), name


def _slot_system_context(org_id: str) -> str:
    slots = get_appointment_store().list_open(org_id, limit=12)
    return (
        "CURRENT OPEN APPOINTMENT SLOTS (offer ONLY these, never invent others): "
        + (", ".join(slots) or "none — apologize, the calendar is full")
        + ". BOOKING RULE (overrides qualification): the moment the customer has "
        "named ONE specific open slot and asked to book it, BOOK IT IMMEDIATELY — "
        "confirm warmly in your reply and append the hidden token "
        "[BOOK: YYYY-MM-DD HH:MM | CustomerName] at the very END of that same reply, "
        "using the slot exactly as listed (leave the name blank if unknown). "
        "Do NOT stall the booking with more questions; anything else (age, "
        "new/returning, department details) may be asked AFTER booking, one at a "
        "time. This chat IS the customer's WhatsApp — you already have their "
        "number; NEVER ask for a contact number. "
        "Never mention the token or the booking system to the customer."
    )


# --- API -----------------------------------------------------------------------

class DemoMessageIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    text: str
    sender: str = Field(default="client", alias="from")  # "client" | "doctor"


class DemoConfigIn(BaseModel):
    client_phone: str | None = None


@router.get("/demo/state")
def demo_state() -> dict:
    org = _org()
    profile = _profile()
    store = get_appointment_store()
    with _lock:
        client_thread, doctor_thread = list(_client_thread), list(_doctor_thread)
    return {
        # Live from the org profile so a console rename syncs into the demo page.
        "business_name": profile.get("name") or "Demo Business",
        "location": _location(profile),
        "client_phone": _client_phone_value(),
        "doctor_phone": DOCTOR_PHONE,
        "client_thread": client_thread,
        "doctor_thread": doctor_thread,
        "handover": _handover,
        "appointments": {"open": store.list_open(org, limit=12), "booked": store.bookings(org)},
    }


@router.get("/demo/appointments/open")
def demo_open_slots() -> dict:
    # Open read: the telecaller polls this to offer live slots on a call.
    return {"open": get_appointment_store().list_open(_org(), limit=12)}


@router.post("/demo/message", dependencies=[Depends(require_demo_key)])
async def demo_message(body: DemoMessageIn) -> dict:
    org = _org()
    if body.sender == "doctor":
        # The doctor talks ONLY to the hospital's AI (never to clients directly).
        # Ops messages (delay / unavailability) act on the calendar and fan out to
        # booked clients; everything else gets a conversational AI reply.
        entry = _append(_doctor_thread, "doctor", body.text)
        summary = handle_doctor_update(org, body.text)
        if summary:
            reply = f"Got it, doctor. {summary}"
            _append(_doctor_thread, "business", reply)
            return {"ok": True, "message": entry, "action": summary}
        reply = await _doctor_chat_reply(org, body.text)
        _append(_doctor_thread, "business", reply)
        return {"ok": True, "message": entry, "action": None}

    global _handover
    inbound = _append(_client_thread, "client", body.text)

    # Escalation: an upset customer is handed to a human — the AI goes silent on
    # this thread until the demo is flushed or handover is cleared via the API.
    if _handover:
        return {"ok": True, "message": inbound, "handover": True}
    if looks_angry(body.text):
        _handover = True
        out = _append(_client_thread, "business", _HANDOVER_LINE)
        _append(_doctor_thread, "system",
                "⚠ Client conversation escalated to the human receptionist "
                f"(trigger: “{body.text[:80]}”). AI paused on the client thread.")
        return {"ok": True, "message": out, "handover": True}
    # Prior turns (excluding the just-recorded inbound) give the brain thread memory —
    # same mapping the Inbox simulator uses: client -> user, business -> assistant.
    with _lock:
        prior = [m for m in _client_thread if m["id"] != inbound["id"]]
    history = [{"role": "user" if m["who"] == "client" else "assistant", "content": m["text"]}
               for m in prior if m["who"] in ("client", "business") and m["text"]]

    store = get_appointment_store()
    try:
        res = await get_playground().chat(org_id=org, text=body.text, history=history[-12:],
                                          extra_system=_slot_system_context(org))
        reply = res.reply
    except Exception as exc:  # a provider hiccup must never fail the demo endpoint
        _log.warning("demo_chat_failed", org_id=org, error=str(exc))
        reply = _TRANSIENT_REPLY

    visible, slot, name = extract_book_token(reply)
    booked = False
    if slot:
        booked = store.book(org, slot, _client_phone_value(), name=name, via="chat")
        if booked:
            out = _append(_client_thread, "business", visible)
            # The lock fan-out appends the client confirmation + doctor notification.
            notify_booking(org, slot=slot, phone=_client_phone_value(), name=name, via="chat")
        else:
            # Lost the race (e.g. a voice caller took it mid-chat): apologize with
            # live alternatives instead of confirming a slot we don't hold.
            alts = store.list_open(org, limit=3)
            out = _append(_client_thread, "business",
                          "So sorry — that slot was just taken. The nearest open slots are: "
                          + ", ".join(alts) + ". Which one works for you?")
    else:
        out = _append(_client_thread, "business", visible)
    return {"ok": True, "message": out, "booked": slot if (slot and booked) else None}


@router.post("/demo/config", dependencies=[Depends(require_demo_key)])
def demo_config(body: DemoConfigIn) -> dict:
    global _client_phone
    if body.client_phone and body.client_phone.strip():
        _client_phone = body.client_phone.strip()
    return {"ok": True, "client_phone": _client_phone_value()}


class HandoverIn(BaseModel):
    active: bool = False


@router.post("/demo/handover", dependencies=[Depends(require_demo_key)])
def demo_handover(body: HandoverIn) -> dict:
    """The human receptionist resolves the escalation → hand the thread back."""
    global _handover
    _handover = body.active
    if not body.active:
        _append(_client_thread, "system", "You're chatting with our assistant again.")
    return {"ok": True, "handover": _handover}


@router.post("/demo/flush", dependencies=[Depends(require_demo_key)])
def demo_flush() -> dict:
    global _handover
    _handover = False
    with _lock:
        _client_thread.clear()
        _doctor_thread.clear()
    get_appointment_store().clear(_org())
    # Best-effort org cleanup: the chat demo runs on the playground sandbox (no repo
    # conversations); a booking may have created a lead via resolve_contact_conversation,
    # but the MOCK repo exposes no delete — acceptable residue for a demo reset.
    return {"ok": True}


# --- standalone demo page --------------------------------------------------------

_STATIC = Path(__file__).resolve().parents[2] / "static"  # app/static


@page_router.get("/demo", include_in_schema=False)
def demo_page():
    # Another workstream owns app/static/demo.html — serve it when present.
    # no-store: this page is actively edited during dev/demo sessions and
    # FileResponse otherwise leaves caching to browser heuristics — a stale
    # tab can silently run yesterday's JS with no visible sign anything is
    # wrong (a click that looks like it "does nothing" is actually running
    # dead code, not failing).
    no_cache = {"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"}
    page = _STATIC / "demo.html"
    if page.exists():
        return FileResponse(str(page), headers=no_cache)
    return HTMLResponse(
        "<!doctype html><title>Demo</title>"
        "<h1>WhatsApp demo</h1><p>app/static/demo.html has not been built yet.</p>",
        headers=no_cache,
    )
