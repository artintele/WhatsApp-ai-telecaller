"""Scheduling agent: book / reschedule / cancel via calendar tool-calls.

Exposes ``TOOLS`` (the function schemas the RAG model calls) and a
``SchedulingAgent`` that executes them: it writes to the calendar, (re)schedules
T-24h/T-2h reminders through the ``ReminderScheduler``, and sends a confirmation
back through the anti-ban gate. Booking/reschedule confirmations are free-form
(the user just messaged, so the 24h window is open); reminders are templates.

Reschedule updates the SAME calendar event (write-back), cancels the old reminders,
and schedules new ones.

Phase: 1.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.antiban.gate import GateResult, OutboundRequest, send_outbound
from app.scheduling.calendar_providers import CalendarEvent, CalendarProvider
from app.scheduling.reminders import ReminderJob, ReminderScheduler, plan_reminders
from app.utils.time_windows import utcnow

# Tool schemas advertised to the RAG model (OpenAI-style function definitions).
TOOLS: list[dict] = [
    {
        "name": "book_demo",
        "description": "Book a demo/consultation for the contact at a specific start time.",
        "parameters": {
            "type": "object",
            "properties": {
                "start_iso": {"type": "string", "description": "ISO-8601 start datetime"},
                "summary": {"type": "string"},
            },
            "required": ["start_iso"],
        },
    },
    {
        "name": "reschedule_demo",
        "description": "Move an existing booking to a new start time.",
        "parameters": {
            "type": "object",
            "properties": {"new_start_iso": {"type": "string"}},
            "required": ["new_start_iso"],
        },
    },
    {
        "name": "cancel_demo",
        "description": "Cancel an existing booking.",
        "parameters": {"type": "object", "properties": {}},
    },
]

_CONFIRM = {
    "booked": {
        "en": "You're booked for {when}. We'll remind you before. See you then!",
        "hi": "आपकी बुकिंग {when} के लिए हो गई है। हम पहले याद दिला देंगे।",
        "hinglish": "Aapki booking {when} ke liye ho gayi hai. Hum pehle remind kar denge!",
    },
    "rescheduled": {
        "en": "Done — moved to {when}. Talk to you then!",
        "hi": "हो गया — {when} पर बदल दिया है।",
        "hinglish": "Ho gaya — {when} pe move kar diya. Milte hain!",
    },
    "cancelled": {
        "en": "Your booking is cancelled. Reach out anytime to rebook.",
        "hi": "आपकी बुकिंग रद्द कर दी गई है।",
        "hinglish": "Aapki booking cancel kar di hai. Kabhi bhi rebook kar sakte hain.",
    },
}


@dataclass(slots=True)
class Booking:
    event: CalendarEvent
    language: str
    reminder_handles: list[str] = field(default_factory=list)


class SchedulingAgent:
    def __init__(
        self,
        *,
        calendar: CalendarProvider,
        scheduler: ReminderScheduler,
        bsp: Any,
        default_duration_min: int = 30,
        pacer: Any | None = None,
        quality_watch: Any | None = None,
        logger: Any | None = None,
    ) -> None:
        self._calendar = calendar
        self._scheduler = scheduler
        self._bsp = bsp
        self._duration = timedelta(minutes=default_duration_min)
        self._pacer = pacer
        self._quality_watch = quality_watch
        self._logger = logger

    # --- reminder enqueue helpers ------------------------------------------

    def _payload(self, contact: Any, conversation: Any, job: ReminderJob,
                 start: datetime, language: str) -> dict:
        return {
            "job": {
                "kind": job.kind, "send_at": job.send_at.isoformat(),
                "appointment_id": job.appointment_id, "template_name": job.template_name,
            },
            "contact_id": str(getattr(contact, "id", "")),
            "conversation_id": str(getattr(conversation, "id", "")),
            "appointment_start": start.isoformat(),
            "language": language,
        }

    def _schedule_reminders(self, contact, conversation, event: CalendarEvent,
                            language: str, now: datetime) -> list[str]:
        handles: list[str] = []
        for job in plan_reminders(event.start, appointment_id=event.id, now=now):
            handle = self._scheduler.enqueue(job, payload=self._payload(contact, conversation, job, event.start, language))
            handles.append(handle)
        return handles

    def _cancel_reminders(self, handles: list[str]) -> None:
        for handle in handles:
            self._scheduler.cancel(handle)

    async def _send_confirmation(self, *, contact, conversation, text: str, now: datetime) -> GateResult:
        req = OutboundRequest(
            contact=contact, conversation=conversation, intent="confirmation", text=text, now=now
        )
        return await send_outbound(
            req, bsp=self._bsp, pacer=self._pacer, quality_watch=self._quality_watch, logger=self._logger
        )

    @staticmethod
    def _confirm_text(kind: str, language: str, when: datetime) -> str:
        templates = _CONFIRM[kind]
        return templates.get(language, templates["en"]).format(when=when.strftime("%a %d %b, %I:%M %p"))

    # --- public operations (tool-call targets) -----------------------------

    async def book(self, *, contact, conversation, start: datetime, summary: str = "Demo",
                   language: str = "en", now: datetime | None = None) -> Booking:
        now = now or utcnow()
        event = await self._calendar.create_event(
            start=start, end=start + self._duration, summary=summary,
            attendee=getattr(contact, "wa_id", None),
        )
        handles = self._schedule_reminders(contact, conversation, event, language, now)
        await self._send_confirmation(
            contact=contact, conversation=conversation,
            text=self._confirm_text("booked", language, start), now=now,
        )
        return Booking(event=event, language=language, reminder_handles=handles)

    async def reschedule(self, *, contact, conversation, booking: Booking,
                         new_start: datetime, now: datetime | None = None) -> Booking:
        now = now or utcnow()
        # Write the change back to the SAME calendar event.
        event = await self._calendar.update_event(
            booking.event.id, start=new_start, end=new_start + self._duration
        )
        # Replace reminders for the new time.
        self._cancel_reminders(booking.reminder_handles)
        handles = self._schedule_reminders(contact, conversation, event, booking.language, now)
        await self._send_confirmation(
            contact=contact, conversation=conversation,
            text=self._confirm_text("rescheduled", booking.language, new_start), now=now,
        )
        return Booking(event=event, language=booking.language, reminder_handles=handles)

    async def cancel(self, *, contact, conversation, booking: Booking, now: datetime | None = None) -> None:
        now = now or utcnow()
        await self._calendar.cancel_event(booking.event.id)
        self._cancel_reminders(booking.reminder_handles)
        await self._send_confirmation(
            contact=contact, conversation=conversation,
            text=self._confirm_text("cancelled", booking.language, booking.event.start), now=now,
        )

    async def dispatch_tool_call(
        self, name: str, args: dict, *, contact, conversation,
        booking: Booking | None = None, language: str = "en", now: datetime | None = None,
    ) -> Any:
        """Route an LLM tool call to the matching operation."""
        if name == "book_demo":
            return await self.book(
                contact=contact, conversation=conversation,
                start=datetime.fromisoformat(args["start_iso"]),
                summary=args.get("summary", "Demo"), language=language, now=now,
            )
        if name == "reschedule_demo":
            if booking is None:
                raise ValueError("reschedule_demo requires an existing booking")
            return await self.reschedule(
                contact=contact, conversation=conversation, booking=booking,
                new_start=datetime.fromisoformat(args["new_start_iso"]), now=now,
            )
        if name == "cancel_demo":
            if booking is None:
                raise ValueError("cancel_demo requires an existing booking")
            return await self.cancel(contact=contact, conversation=conversation, booking=booking, now=now)
        raise ValueError(f"Unknown scheduling tool: {name!r}")
