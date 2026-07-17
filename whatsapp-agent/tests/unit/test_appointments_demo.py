"""Appointments engine + two-phone demo backend: slot lock, key guard, token, flush."""

from __future__ import annotations

import os

# Settings are read at import time — provide required env (dummy DB/Redis, never used in MOCK).
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings

get_settings.cache_clear()

from app.api.routes.demo import extract_book_token  # noqa: E402
from app.appointments.store import AppointmentStore, get_appointment_store  # noqa: E402
from app.main import app  # noqa: E402

KEY = {"X-Demo-Key": "demo-key"}
ORG = "org-demo"


@pytest.fixture(autouse=True)
def _fresh_demo():
    """Demo threads + bookings are process-wide singletons — reset around every test."""
    TestClient(app).post("/api/demo/flush", headers=KEY)
    yield
    TestClient(app).post("/api/demo/flush", headers=KEY)


def _operator() -> TestClient:
    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    assert resp.status_code == 204
    client.headers.update({"X-CSRF-Token": client.cookies.get("csrf_token") or ""})
    return client


# --- store: the hard slot-lock ------------------------------------------------

def test_store_double_book_blocked():
    store = AppointmentStore()
    slot = store.list_open(ORG)[0]
    assert store.book(ORG, slot, "+911", name="A", via="chat") is True
    assert store.book(ORG, slot, "+912", name="B", via="call") is False  # taken
    assert store.book(ORG, "2020-01-01 10:00", "+913") is False          # past/off-grid
    assert store.book(ORG, "not-a-slot", "+913") is False                # malformed
    assert [b["phone"] for b in store.bookings(ORG)] == ["+911"]
    assert store.cancel(ORG, slot) is True
    assert slot in store.list_open(ORG)  # cancel frees the slot


def test_store_open_slots_are_future_and_capped():
    store = AppointmentStore()
    slots = store.list_open(ORG, limit=12)
    assert len(slots) == 12 and slots == sorted(slots)
    assert all(s.split(" ")[1] in {f"{h:02d}:00" for h in range(10, 18)} for s in slots)


# --- POST /api/appointments/book (telecaller path) -----------------------------

def test_book_conflict_returns_409_with_alternatives():
    c = TestClient(app)
    slot = c.get("/api/demo/appointments/open").json()["open"][0]
    ok = c.post("/api/appointments/book", headers=KEY,
                json={"slot": slot, "phone": "+919999999999", "name": "Asha", "via": "call"})
    assert ok.status_code == 200 and ok.json() == {"ok": True, "slot": slot}

    dup = c.post("/api/appointments/book", headers=KEY,
                 json={"slot": slot, "phone": "+917777777777", "via": "call"})
    assert dup.status_code == 409
    body = dup.json()
    assert body["ok"] is False and body["reason"] == "slot_taken"
    assert 1 <= len(body["open"]) <= 6 and slot not in body["open"]


def test_book_requires_demo_key():
    c = TestClient(app)
    slot = c.get("/api/demo/appointments/open").json()["open"][0]
    assert c.post("/api/appointments/book",
                  json={"slot": slot, "phone": "+911", "via": "call"}).status_code == 403
    assert c.post("/api/demo/flush").status_code == 403
    assert c.post("/api/demo/message", json={"text": "hi", "from": "client"}).status_code == 403


def test_booking_mirrors_into_demo_threads():
    c = TestClient(app)
    open_slots = c.get("/api/demo/appointments/open").json()["open"]

    # The demo client's phone -> confirmation in the client thread + doctor notice.
    c.post("/api/appointments/book", headers=KEY,
           json={"slot": open_slots[0], "phone": "+919999999999", "name": "Asha", "via": "call"})
    state = c.get("/api/demo/state").json()
    assert any(open_slots[0] in m["text"] and state["business_name"] in m["text"]
               for m in state["client_thread"])
    assert any(open_slots[0] in m["text"] for m in state["doctor_thread"])

    # Any other caller -> doctor notification only, naming the caller's number.
    before = len(state["client_thread"])
    c.post("/api/appointments/book", headers=KEY,
           json={"slot": open_slots[1], "phone": "+917777777777", "via": "call"})
    state = c.get("/api/demo/state").json()
    assert len(state["client_thread"]) == before
    assert any("+917777777777" in m["text"] for m in state["doctor_thread"])


def test_operator_view_lists_bookings():
    c = TestClient(app)
    slot = c.get("/api/demo/appointments/open").json()["open"][0]
    c.post("/api/appointments/book", headers=KEY,
           json={"slot": slot, "phone": "+919999999999", "name": "Asha", "via": "call"})
    view = _operator().get("/api/appointments").json()
    assert slot not in view["open"]
    assert [(b["slot"], b["via"], b["name"]) for b in view["booked"]] == [(slot, "call", "Asha")]


# --- the hidden [BOOK: …] token -------------------------------------------------

def test_book_token_parsed_and_stripped():
    text, slot, name = extract_book_token("See you then! [BOOK: 2030-01-02 11:00 | Asha]")
    assert (text, slot, name) == ("See you then!", "2030-01-02 11:00", "Asha")


def test_book_token_without_name():
    text, slot, name = extract_book_token("Done. [BOOK: 2030-01-02 11:00]")
    assert (text, slot, name) == ("Done.", "2030-01-02 11:00", None)
    text, slot, name = extract_book_token("Done. [BOOK: 2030-01-02 11:00 | ]")
    assert (text, slot, name) == ("Done.", "2030-01-02 11:00", None)


def test_book_token_absent_or_malformed():
    assert extract_book_token("No token here.") == ("No token here.", None, None)
    # A malformed slot must not book anything — the token is left visible untouched.
    assert extract_book_token("[BOOK: tomorrow 11am]") == ("[BOOK: tomorrow 11am]", None, None)
    assert extract_book_token("") == ("", None, None)


def test_demo_client_message_gets_ai_reply():
    # No LLM key in tests -> the playground's deterministic grounded reply; the demo
    # must still answer (and never emit a raw token into the visible thread).
    c = TestClient(app)
    res = c.post("/api/demo/message", headers=KEY, json={"text": "hi", "from": "client"})
    assert res.status_code == 200 and res.json()["message"]["who"] == "business"
    state = c.get("/api/demo/state").json()
    assert [m["who"] for m in state["client_thread"]] == ["client", "business"]
    assert "[BOOK:" not in state["client_thread"][-1]["text"]


def test_demo_doctor_gets_ai_replies_and_never_touches_client_thread():
    c = TestClient(app)
    # An ops update acts on the calendar and answers as the hospital.
    c.post("/api/demo/message", headers=KEY, json={"text": "running late by 20 mins", "from": "doctor"})
    state = c.get("/api/demo/state").json()
    assert [m["who"] for m in state["doctor_thread"]] == ["doctor", "business"]
    assert "nobody to notify" in state["doctor_thread"][-1]["text"]
    assert state["client_thread"] == []  # doctor never reaches the client directly
    # A non-ops message gets a conversational hospital reply too.
    c.post("/api/demo/message", headers=KEY, json={"text": "good morning team", "from": "doctor"})
    state = c.get("/api/demo/state").json()
    assert state["doctor_thread"][-1]["who"] == "business"
    assert state["client_thread"] == []


def test_angry_client_is_handed_to_a_human_and_ai_goes_silent():
    c = TestClient(app)
    r = c.post("/api/demo/message", headers=KEY,
               json={"text": "This is RIDICULOUS, let me talk to a real person!!", "from": "client"})
    assert r.json().get("handover") is True
    state = c.get("/api/demo/state").json()
    assert state["handover"] is True
    assert "front-desk" in state["client_thread"][-1]["text"]
    assert any("escalated" in m["text"] for m in state["doctor_thread"])  # hospital notified
    # AI stays silent while a human owns the thread.
    before = len(state["client_thread"])
    c.post("/api/demo/message", headers=KEY, json={"text": "hello?", "from": "client"})
    state = c.get("/api/demo/state").json()
    assert len(state["client_thread"]) == before + 1  # only the client's own message
    # The receptionist hands the thread back.
    c.post("/api/demo/handover", headers=KEY, json={"active": False})
    assert c.get("/api/demo/state").json()["handover"] is False


# --- flush -----------------------------------------------------------------------

def test_flush_clears_threads_and_bookings():
    c = TestClient(app)
    slot = c.get("/api/demo/appointments/open").json()["open"][0]
    c.post("/api/appointments/book", headers=KEY,
           json={"slot": slot, "phone": "+919999999999", "via": "call"})
    c.post("/api/demo/message", headers=KEY, json={"text": "note", "from": "doctor"})
    assert get_appointment_store().bookings(ORG)

    assert c.post("/api/demo/flush", headers=KEY).json() == {"ok": True}
    state = c.get("/api/demo/state").json()
    assert state["client_thread"] == [] and state["doctor_thread"] == []
    assert state["appointments"]["booked"] == []
    assert slot in state["appointments"]["open"]


# --- doctor control channel: delays + unavailability ---------------------------

from app.api.routes.demo import parse_doctor_update  # noqa: E402


def test_parse_doctor_delay_variants():
    assert parse_doctor_update("stuck in traffic, delayed by 30 minutes") == {"kind": "delay", "minutes": 30}
    assert parse_doctor_update("running behind by 45 mins") == {"kind": "delay", "minutes": 45}
    assert parse_doctor_update("I'll be an hour late")["minutes"] == 60
    assert parse_doctor_update("delayed by half an hour")["minutes"] == 30
    assert parse_doctor_update("I'm delayed a bit")["minutes"] == 30  # sane default


def test_parse_doctor_unavailable_variants():
    got = parse_doctor_update("I won't be available tomorrow at 3 pm")
    assert got["kind"] == "unavailable" and got["hour"] == 15 and got["day_offset"] == 1
    got = parse_doctor_update("not available at 12pm today")
    assert got["hour"] == 12 and got["day_offset"] == 0
    got = parse_doctor_update("cancel my 2026-07-17 14:00")
    assert got["slot"] == "2026-07-17 14:00"
    assert parse_doctor_update("not available")["kind"] == "unavailable"  # asks for time
    assert parse_doctor_update("see you soon") == {"kind": None}


def test_store_block_cancels_and_locks():
    store = AppointmentStore()
    slot = store.list_open(ORG)[0]
    assert store.book(ORG, slot, "+911", name="Rahul") is True
    res = store.block(ORG, slot)
    assert res["ok"] is True and res["cancelled"]["name"] == "Rahul"
    assert slot not in store.list_open(ORG)              # blocked slots never reopen
    assert store.book(ORG, slot, "+912") is False        # and can't be booked
    assert store.block(ORG, "not-a-slot")["ok"] is False


def test_doctor_delay_message_notifies_booked_client():
    client = TestClient(app)
    slot = get_appointment_store().list_open(ORG)[0]
    state = client.get("/api/demo/state").json()
    r = client.post("/api/appointments/book", headers=KEY,
                    json={"slot": slot, "phone": state["client_phone"], "name": "Rahul", "via": "chat"})
    assert r.status_code == 200
    r = client.post("/api/demo/message", headers=KEY,
                    json={"text": "Stuck in traffic, delayed by 30 minutes", "from": "doctor"})
    assert r.status_code == 200 and "1 client" in (r.json()["action"] or "")
    state = client.get("/api/demo/state").json()
    delay_msgs = [m for m in state["client_thread"] if "delayed" in m["text"]]
    assert delay_msgs and "30 minutes" in delay_msgs[-1]["text"]


def test_doctor_unavailable_cancels_notifies_and_blocks():
    client = TestClient(app)
    slot = get_appointment_store().list_open(ORG)[0]
    state = client.get("/api/demo/state").json()
    client.post("/api/appointments/book", headers=KEY,
                json={"slot": slot, "phone": state["client_phone"], "name": "Rahul", "via": "chat"})
    r = client.post("/api/demo/message", headers=KEY,
                    json={"text": f"I'm not available at {slot}, cancel it", "from": "doctor"})
    action = r.json()["action"] or ""
    assert "marked unavailable" in action and "cancelled" in action
    state = client.get("/api/demo/state").json()
    assert any("cancelled" in m["text"] and slot in m["text"] for m in state["client_thread"])
    assert slot not in state["appointments"]["open"]
    assert all(b["slot"] != slot for b in state["appointments"]["booked"])
    # and nobody else can grab it now
    r = client.post("/api/appointments/book", headers=KEY,
                    json={"slot": slot, "phone": "+917777", "via": "call"})
    assert r.status_code == 409
