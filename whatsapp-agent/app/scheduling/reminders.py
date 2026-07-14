"""T-24h / T-2h appointment reminders, sent as UTILITY templates via the gate.

Two layers, kept separate so the logic is testable without Celery/Redis:
  * ``plan_reminders`` (pure) computes the reminder send times, dropping any
    already in the past.
  * ``send_reminder`` builds a template OutboundRequest and pushes it through the
    anti-ban gate (so consent/quality/pacing still apply) — reminders are UTILITY
    templates because they fire outside the 24h window.

Enqueueing is delegated to a ``ReminderScheduler`` (Celery in prod; a fake in tests).

Phase: 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from app.antiban.gate import GateResult, OutboundRequest, send_outbound
from app.utils.time_windows import utcnow

# (label, lead time before appointment, utility template name)
DEFAULT_REMINDERS: list[tuple[str, timedelta, str]] = [
    ("T-24h", timedelta(hours=24), "appointment_reminder_24h"),
    ("T-2h", timedelta(hours=2), "appointment_reminder_2h"),
]


@dataclass(slots=True)
class ReminderJob:
    kind: str
    send_at: datetime
    appointment_id: str
    template_name: str


class ReminderScheduler(Protocol):
    def enqueue(self, job: ReminderJob, *, payload: dict) -> str: ...
    def cancel(self, handle: str) -> None: ...


def plan_reminders(
    appointment_start: datetime,
    *,
    appointment_id: str,
    now: datetime | None = None,
    reminders: list[tuple[str, timedelta, str]] = DEFAULT_REMINDERS,
) -> list[ReminderJob]:
    """Reminder jobs whose send time is still in the future."""
    now = now or utcnow()
    jobs: list[ReminderJob] = []
    for kind, lead, template_name in reminders:
        send_at = appointment_start - lead
        if send_at > now:
            jobs.append(ReminderJob(kind, send_at, appointment_id, template_name))
    return jobs


def _reminder_components(when: datetime, language: str) -> list[dict]:
    """Single body parameter with the appointment time (template body = {{1}})."""
    return [{"type": "body", "parameters": [{"type": "text", "text": when.isoformat()}]}]


async def send_reminder(
    job: ReminderJob,
    *,
    contact: Any,
    conversation: Any,
    bsp: Any,
    language: str,
    appointment_start: datetime,
    components: list[dict] | None = None,
    now: datetime | None = None,
    pacer: Any | None = None,
    quality_watch: Any | None = None,
    logger: Any | None = None,
) -> GateResult:
    """Send one reminder as a UTILITY template through the anti-ban gate."""
    req = OutboundRequest(
        contact=contact,
        conversation=conversation,
        intent="reminder",
        template_name=job.template_name,
        template_language=language,
        components=components or _reminder_components(appointment_start, language),
        now=now,
    )
    return await send_outbound(req, bsp=bsp, pacer=pacer, quality_watch=quality_watch, logger=logger)
