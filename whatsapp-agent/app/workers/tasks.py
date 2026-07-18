"""Celery tasks + the production ReminderScheduler.

``CeleryReminderScheduler`` enqueues reminders with an ETA (eta=send_at) and
revokes them on reschedule/cancel. The task body rebuilds the contact/conversation
from the DB, builds the configured BSP, and runs ``send_reminder`` through the gate.

Celery is referenced only via objects passed in / lazy imports, so this module
imports cleanly without Celery installed.

Phase: 1.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.scheduling.reminders import ReminderJob, send_reminder


class CeleryReminderScheduler:
    """Production scheduler: ETA-based Celery enqueue, revoke to cancel."""

    def __init__(self, task: Any) -> None:
        self._task = task

    def enqueue(self, job: ReminderJob, *, payload: dict) -> str:
        result = self._task.apply_async(kwargs={"payload": payload}, eta=job.send_at)
        return result.id

    def cancel(self, handle: str) -> None:
        self._task.app.control.revoke(handle)


async def _run_reminder(payload: dict) -> Any:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.bsp.factory import get_bsp
    from app.core.config import get_settings
    from app.db.models.contact import Contact
    from app.db.models.conversation import Conversation

    settings = get_settings()
    job_d = payload["job"]
    job = ReminderJob(
        kind=job_d["kind"],
        send_at=datetime.fromisoformat(job_d["send_at"]),
        appointment_id=job_d["appointment_id"],
        template_name=job_d["template_name"],
    )
    appointment_start = datetime.fromisoformat(payload["appointment_start"])

    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        contact = session.get(Contact, payload["contact_id"])
        conversation = session.get(Conversation, payload["conversation_id"])
        bsp = get_bsp(settings)
        return await send_reminder(
            job,
            contact=contact,
            conversation=conversation,
            bsp=bsp,
            language=payload["language"],
            appointment_start=appointment_start,
        )


def register_reminder_task(celery: Any) -> Any:
    """Register the reminder task on a Celery app and return it."""
    import asyncio

    @celery.task(name="reminders.send")
    def reminders_send(payload: dict) -> Any:
        return asyncio.run(_run_reminder(payload))

    return reminders_send


async def _poll_all_numbers() -> int:
    """Poll every live number's quality/tier from the BSP and run the breaker + ramp."""
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from app.antiban import pacing
    from app.antiban.quality_watch import DbQualityRepository, CircuitAction, poll_number
    from app.bsp.factory import get_bsp
    from app.core.config import get_settings
    from app.db.models.number import Number
    from app.utils.time_windows import utcnow

    settings = get_settings()
    engine = create_engine(settings.database_url)
    polled = 0
    with Session(engine) as session:
        bsp = get_bsp(settings)
        repo = DbQualityRepository(session)
        numbers = session.execute(
            select(Number).where(Number.status.in_(["active", "warming"]))
        ).scalars().all()
        for number in numbers:
            action = await poll_number(number, bsp=bsp, repo=repo)
            if action in (CircuitAction.OK, CircuitAction.RESUME):
                pacing.advance_warmup(number, now=utcnow())
            polled += 1
        session.commit()
    return polled


def register_quality_poller(celery: Any) -> Any:
    """Register the quality-poll task on a Celery app and return it."""
    import asyncio

    @celery.task(name="quality.poll")
    def quality_poll() -> Any:
        return asyncio.run(_poll_all_numbers())

    return quality_poll


async def _dispatch_due_sends() -> Any:
    """Deliver due follow-ups + activate scheduled broadcasts (production beat task)."""
    from app.api.db_repo import DbOperatorRepository
    from app.bsp.factory import get_bsp
    from app.core.config import get_settings
    from app.scheduling.dispatcher import run_once

    settings = get_settings()
    return await run_once(DbOperatorRepository(), get_bsp(settings))


def register_send_dispatcher(celery: Any) -> Any:
    """Register the periodic send-dispatch task (prod: SEND_SCHEDULER=celery)."""
    import asyncio

    @celery.task(name="sends.dispatch")
    def dispatch_sends() -> Any:
        return asyncio.run(_dispatch_due_sends())

    return dispatch_sends


class CelerySequenceScheduler:
    """Production sequence scheduler: ETA-based Celery enqueue, revoke to cancel."""

    def __init__(self, task: Any) -> None:
        self._task = task

    def enqueue(self, enrollment_id: Any, *, run_at: Any) -> str:
        result = self._task.apply_async(kwargs={"enrollment_id": str(enrollment_id)}, eta=run_at)
        return result.id

    def cancel(self, handle: str) -> None:
        self._task.app.control.revoke(handle)


async def _run_sequence_step(enrollment_id: str, scheduler: Any) -> Any:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.bsp.factory import get_bsp
    from app.core.config import get_settings
    from app.db.models.contact import Contact
    from app.db.models.conversation import Conversation
    from app.db.models.sequence import Sequence, SequenceEnrollment
    from app.sequencer.engine import SequenceEngine

    settings = get_settings()
    engine_db = create_engine(settings.database_url)
    with Session(engine_db) as session:
        enrollment = session.get(SequenceEnrollment, enrollment_id)
        if enrollment is None or enrollment.state != "active":
            return None
        sequence = session.get(Sequence, enrollment.sequence_id)
        contact = session.get(Contact, enrollment.contact_id)
        conversation = (
            session.query(Conversation).filter_by(contact_id=enrollment.contact_id).first()
        )
        bsp = get_bsp(settings)
        engine = SequenceEngine(
            bsp=bsp, scheduler=scheduler,
            per_contact_cap=settings.frequency_cap_per_contact_per_day,
        )
        result = await engine.run_step(
            enrollment, sequence=sequence, contact=contact, conversation=conversation
        )
        session.commit()
        return result.reason


def register_sequence_step_task(celery: Any) -> Any:
    """Register the sequence-step task on a Celery app and return it."""
    import asyncio

    @celery.task(name="sequence.step", bind=True)
    def sequence_step(self, enrollment_id: str) -> Any:
        scheduler = CelerySequenceScheduler(self)
        return asyncio.run(_run_sequence_step(enrollment_id, scheduler))

    return sequence_step
