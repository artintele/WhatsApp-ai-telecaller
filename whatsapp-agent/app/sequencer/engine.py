"""Event-driven follow-up sequencer.

Enroll a contact by lead stage (incomplete_form, missing_docs, pending_payment),
then drip the sequence's steps:
  * window-aware — free-form inside the 24h window, approved template outside (the
    engine picks; the gate still enforces);
  * every step routes through the anti-ban gate;
  * an engine-level per-contact frequency cap defers steps that would over-message;
  * a reply or conversion halts the sequence immediately (no further steps);
  * scheduled steps run via a Celery ``SequenceScheduler`` (a fake in tests).

Phase: 2.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol, runtime_checkable

from app.antiban.gate import Disposition, OutboundRequest, send_outbound
from app.antiban.pacing import InMemoryCounterStore
from app.utils.time_windows import is_window_open, utcnow

ACTIVE, COMPLETED, PAUSED, CANCELLED = "active", "completed", "paused", "cancelled"

# Lead stage -> sequence key (which drip to enroll into).
STAGE_SEQUENCES = {
    "incomplete_form": "incomplete_form_nudge",
    "missing_docs": "missing_docs_nudge",
    "pending_payment": "pending_payment_nudge",
}


@runtime_checkable
class SequenceScheduler(Protocol):
    def enqueue(self, enrollment_id: Any, *, run_at: datetime) -> str: ...
    def cancel(self, handle: str) -> None: ...


@dataclass(slots=True)
class StepResult:
    sent: bool
    reason: str
    disposition: Disposition | None = None
    advanced: bool = False
    next_run_at: datetime | None = None


class SequenceEngine:
    def __init__(
        self,
        *,
        bsp: Any,
        scheduler: SequenceScheduler,
        counter_store: Any | None = None,
        per_contact_cap: int = 1,
        pacer: Any | None = None,
        quality_watch: Any | None = None,
        logger: Any | None = None,
    ) -> None:
        self._bsp = bsp
        self._scheduler = scheduler
        self._counter = counter_store or InMemoryCounterStore()
        self.per_contact_cap = per_contact_cap
        self._pacer = pacer
        self._quality_watch = quality_watch
        self._logger = logger
        self._handles: dict[str, str] = {}

    # --- scheduling helpers -------------------------------------------------

    def _schedule(self, enrollment: Any, run_at: datetime) -> None:
        enrollment.next_run_at = run_at
        self._handles[str(enrollment.id)] = self._scheduler.enqueue(enrollment.id, run_at=run_at)

    def _cancel(self, enrollment: Any) -> None:
        handle = self._handles.pop(str(enrollment.id), None)
        if handle is not None:
            self._scheduler.cancel(handle)

    @staticmethod
    def _offset(step: dict) -> timedelta:
        return timedelta(hours=float(step.get("offset_hours", 24)))

    # --- enrollment + lifecycle --------------------------------------------

    def enroll(self, *, sequence: Any, contact: Any, conversation: Any,
               enrollment: Any | None = None, now: datetime | None = None) -> Any:
        now = now or utcnow()
        if enrollment is None:
            from app.db.models.sequence import SequenceEnrollment

            enrollment = SequenceEnrollment(sequence_id=sequence.id, contact_id=contact.id)
        enrollment.state = ACTIVE
        enrollment.current_step = 0
        enrollment.enrolled_at = now
        steps = sequence.steps or []
        first_at = now + (self._offset(steps[0]) if steps else timedelta())
        self._schedule(enrollment, first_at)
        return enrollment

    def stop_on_reply(self, enrollment: Any) -> None:
        """A reply halts the drip immediately."""
        self._halt(enrollment, state=CANCELLED)

    def stop_on_conversion(self, enrollment: Any, *, now: datetime | None = None) -> None:
        self._halt(enrollment, state=COMPLETED, now=now)

    def _halt(self, enrollment: Any, *, state: str, now: datetime | None = None) -> None:
        if enrollment.state == ACTIVE:
            enrollment.state = state
            if state == COMPLETED:
                enrollment.completed_at = now or utcnow()
            self._cancel(enrollment)

    # --- step execution -----------------------------------------------------

    def _freq_key(self, contact: Any) -> str:
        return f"seq:{getattr(contact, 'id', None)}"

    def _build_request(self, step: dict, contact: Any, conversation: Any,
                       now: datetime) -> OutboundRequest | None:
        """Window-aware: free-form text inside the 24h window, else template."""
        window_open = is_window_open(getattr(conversation, "window_expires_at", None), now)
        if window_open and step.get("text"):
            return OutboundRequest(contact=contact, conversation=conversation, intent="sequence",
                                   text=step["text"], now=now)
        if step.get("template_name"):
            return OutboundRequest(
                contact=contact, conversation=conversation, intent="sequence",
                template_name=step["template_name"],
                template_language=step.get("template_language", "en"),
                components=step.get("components"), now=now,
            )
        return None  # window closed and no template -> can't legally send now

    async def run_step(self, enrollment: Any, *, sequence: Any, contact: Any,
                       conversation: Any, now: datetime | None = None) -> StepResult:
        # Stopped (reply/conversion/cancel) -> never send, even if a task fired late.
        if enrollment.state != ACTIVE:
            return StepResult(sent=False, reason="not_active")

        now = now or utcnow()
        steps = sequence.steps or []
        if enrollment.current_step >= len(steps):
            self._halt(enrollment, state=COMPLETED, now=now)
            return StepResult(sent=False, reason="completed")

        step = steps[enrollment.current_step]

        # Engine-level per-contact frequency cap.
        if self._counter.count(self._freq_key(contact), now.date()) >= self.per_contact_cap:
            self._schedule(enrollment, now + timedelta(days=1))
            return StepResult(sent=False, reason="frequency_cap", next_run_at=enrollment.next_run_at)

        req = self._build_request(step, contact, conversation, now)
        if req is None:
            self._schedule(enrollment, now + timedelta(hours=6))  # retry inside a window later
            return StepResult(sent=False, reason="outside_window_no_template",
                              next_run_at=enrollment.next_run_at)

        result = await send_outbound(
            req, bsp=self._bsp, pacer=self._pacer, quality_watch=self._quality_watch, logger=self._logger
        )

        if result.disposition is Disposition.SENT:
            self._counter.incr(self._freq_key(contact), now.date())
            return self._advance(enrollment, steps, now)

        # Suppressed: consent loss stops the sequence; transient blocks just defer.
        if result.blocked_by == "consent":
            self._halt(enrollment, state=CANCELLED)
            return StepResult(sent=False, reason="halted:consent", disposition=result.disposition)
        self._schedule(enrollment, now + timedelta(hours=2))
        return StepResult(sent=False, reason=f"deferred:{result.blocked_by}",
                          disposition=result.disposition, next_run_at=enrollment.next_run_at)

    def _advance(self, enrollment: Any, steps: list, now: datetime) -> StepResult:
        enrollment.current_step += 1
        if enrollment.current_step >= len(steps):
            self._halt(enrollment, state=COMPLETED, now=now)
            return StepResult(sent=True, reason="sent:last", disposition=Disposition.SENT, advanced=True)
        self._schedule(enrollment, now + self._offset(steps[enrollment.current_step]))
        return StepResult(sent=True, reason="sent", disposition=Disposition.SENT, advanced=True,
                          next_run_at=enrollment.next_run_at)
