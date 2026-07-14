"""Full book -> remind -> reschedule loop in MOCK mode (no Celery/Calendar/DB)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.antiban.gate import Disposition
from app.antiban.pacing import StubPacer
from app.bsp.providers.mock import MockBSP
from app.scheduling.agent import SchedulingAgent
from app.scheduling.calendar_providers import MockCalendarProvider
from app.scheduling.reminders import ReminderJob, plan_reminders, send_reminder
from app.services import conversation_router as router
from app.services.conversation_router import SendMode

T0 = datetime(2026, 1, 1, 9, 0, 0, tzinfo=timezone.utc)
APPT = T0 + timedelta(days=3)


class FakeScheduler:
    def __init__(self):
        self.jobs: list[tuple[str, ReminderJob, dict]] = []
        self.cancelled: set[str] = set()
        self._n = 0

    def enqueue(self, job, *, payload):
        self._n += 1
        handle = f"h{self._n}"
        self.jobs.append((handle, job, payload))
        return handle

    def cancel(self, handle):
        self.cancelled.add(handle)

    def pending(self):
        return [(h, j, p) for (h, j, p) in self.jobs if h not in self.cancelled]


def _contact():
    from app.db.models.contact import Contact
    import uuid

    return Contact(id=uuid.uuid4(), wa_id="919812345678", vertical="education", is_opted_in=True,
                   is_unsubscribed=False)


def _conversation():
    from app.db.models.conversation import Conversation
    import uuid

    conv = Conversation(id=uuid.uuid4(), contact_id=uuid.uuid4(), vertical="education", state="open")
    router.register_inbound(conv, message_at=T0)  # open the 24h window at T0
    return conv


def _agent(bsp, calendar, scheduler):
    # Generous pacing cap so multiple sends in the loop aren't throttled by the stub.
    return SchedulingAgent(calendar=calendar, scheduler=scheduler, bsp=bsp,
                           pacer=StubPacer(per_contact_cap=10))


def test_plan_reminders_skips_past():
    future = plan_reminders(APPT, appointment_id="evt-1", now=T0)
    assert [j.kind for j in future] == ["T-24h", "T-2h"]
    # Appointment 1h away -> both reminder times are already in the past.
    assert plan_reminders(T0 + timedelta(hours=1), appointment_id="evt-1", now=T0) == []


async def test_book_creates_event_schedules_reminders_and_confirms():
    bsp, calendar, scheduler = MockBSP(), MockCalendarProvider(), FakeScheduler()
    contact, conversation = _contact(), _conversation()

    booking = await _agent(bsp, calendar, scheduler).book(
        contact=contact, conversation=conversation, start=APPT, language="hinglish", now=T0
    )

    # Calendar event created at the requested time.
    assert calendar.events[booking.event.id].start == APPT
    # Two future reminders enqueued.
    assert len(scheduler.pending()) == 2
    assert len(booking.reminder_handles) == 2
    # Confirmation went out free-form (window open).
    assert len(bsp.sent) == 1 and bsp.sent[0]["type"] == "text"


async def test_reminder_sends_as_utility_template():
    bsp, calendar, scheduler = MockBSP(), MockCalendarProvider(), FakeScheduler()
    contact, conversation = _contact(), _conversation()
    pacer = StubPacer(per_contact_cap=10)

    await SchedulingAgent(
        calendar=calendar, scheduler=scheduler, bsp=bsp, pacer=pacer
    ).book(contact=contact, conversation=conversation, start=APPT, language="hinglish", now=T0)

    # Fire the T-2h reminder at its send time.
    _, job, _ = next(p for p in scheduler.pending() if p[1].kind == "T-2h")
    result = await send_reminder(
        job, contact=contact, conversation=conversation, bsp=bsp, language="hinglish",
        appointment_start=APPT, now=APPT - timedelta(hours=2), pacer=pacer,
    )

    assert result.disposition is Disposition.SENT
    assert result.send_mode is SendMode.TEMPLATE          # utility template, not free-form
    last = bsp.sent[-1]
    assert last["type"] == "template"
    assert last["template"]["name"] == job.template_name == "appointment_reminder_2h"


async def test_reschedule_updates_calendar_and_replaces_reminders():
    bsp, calendar, scheduler = MockBSP(), MockCalendarProvider(), FakeScheduler()
    contact, conversation = _contact(), _conversation()
    agent = _agent(bsp, calendar, scheduler)

    booking = await agent.book(contact=contact, conversation=conversation, start=APPT,
                               language="hinglish", now=T0)
    new_start = APPT + timedelta(days=1)

    rebooked = await agent.reschedule(contact=contact, conversation=conversation,
                                      booking=booking, new_start=new_start, now=T0 + timedelta(minutes=5))

    # Same event, calendar written back to the new time.
    assert rebooked.event.id == booking.event.id
    assert calendar.events[booking.event.id].start == new_start
    # Old reminders cancelled, new ones scheduled.
    assert set(booking.reminder_handles) <= scheduler.cancelled
    assert len(scheduler.pending()) == 2
    # Reschedule confirmation sent free-form (window still open).
    assert bsp.sent[-1]["type"] == "text"


async def test_dispatch_tool_call_books():
    bsp, calendar, scheduler = MockBSP(), MockCalendarProvider(), FakeScheduler()
    contact, conversation = _contact(), _conversation()

    booking = await _agent(bsp, calendar, scheduler).dispatch_tool_call(
        "book_demo", {"start_iso": APPT.isoformat(), "summary": "Demo"},
        contact=contact, conversation=conversation, language="en", now=T0,
    )
    assert booking.event.start == APPT
