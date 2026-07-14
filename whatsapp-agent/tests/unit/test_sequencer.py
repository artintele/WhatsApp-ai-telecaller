"""Tests for the follow-up sequencer: stop-on-reply and the frequency cap."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.antiban.pacing import StubPacer
from app.bsp.providers.mock import MockBSP
from app.sequencer.engine import SequenceEngine
from app.services import conversation_router as router

T0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)


class FakeScheduler:
    def __init__(self):
        self.scheduled: list[tuple[str, str]] = []   # (handle, enrollment_id)
        self.cancelled: list[str] = []
        self._n = 0

    def enqueue(self, enrollment_id, *, run_at):
        self._n += 1
        handle = f"s{self._n}"
        self.scheduled.append((handle, str(enrollment_id)))
        return handle

    def cancel(self, handle):
        self.cancelled.append(handle)


def _contact():
    from app.db.models.contact import Contact

    return Contact(id=uuid.uuid4(), wa_id="919812345678", vertical="education",
                   is_opted_in=True, is_unsubscribed=False)


def _conversation():
    from app.db.models.conversation import Conversation

    conv = Conversation(id=uuid.uuid4(), contact_id=uuid.uuid4(), vertical="education", state="open")
    router.register_inbound(conv, message_at=T0)  # 24h window open -> free-form steps
    return conv


def _sequence(steps):
    from app.db.models.sequence import Sequence

    return Sequence(id=uuid.uuid4(), key="incomplete_form_nudge", name="Nudge", steps=steps, is_active=True)


def _enrollment(seq, contact):
    from app.db.models.sequence import SequenceEnrollment

    return SequenceEnrollment(id=uuid.uuid4(), sequence_id=seq.id, contact_id=contact.id, current_step=0)


def _engine(bsp, scheduler, **kw):
    # Permissive gate pacer so the GATE doesn't cap; engine cap is what we test.
    return SequenceEngine(bsp=bsp, scheduler=scheduler, pacer=StubPacer(per_contact_cap=100), **kw)


async def test_reply_mid_sequence_halts_further_messages():
    bsp, scheduler = MockBSP(), FakeScheduler()
    seq = _sequence([{"offset_hours": 0, "text": "step 1"}, {"offset_hours": 24, "text": "step 2"}])
    contact, conversation = _contact(), _conversation()
    engine = _engine(bsp, scheduler, per_contact_cap=10)

    enrollment = engine.enroll(sequence=seq, contact=contact, conversation=conversation, now=T0)

    # Contact replies -> stop immediately.
    engine.stop_on_reply(enrollment)
    assert enrollment.state == "cancelled"
    assert scheduler.cancelled  # pending step revoked

    # Even if the scheduled task still fires, no message goes out.
    result = await engine.run_step(enrollment, sequence=seq, contact=contact,
                                   conversation=conversation, now=T0)
    assert result.sent is False and result.reason == "not_active"
    assert bsp.sent == []


async def test_frequency_cap_defers_second_step_same_day():
    bsp, scheduler = MockBSP(), FakeScheduler()
    seq = _sequence([{"offset_hours": 0, "text": "step 1"}, {"offset_hours": 0, "text": "step 2"}])
    contact, conversation = _contact(), _conversation()
    engine = _engine(bsp, scheduler, per_contact_cap=1)

    enrollment = engine.enroll(sequence=seq, contact=contact, conversation=conversation, now=T0)

    first = await engine.run_step(enrollment, sequence=seq, contact=contact, conversation=conversation, now=T0)
    second = await engine.run_step(enrollment, sequence=seq, contact=contact, conversation=conversation, now=T0)

    assert first.sent is True and first.advanced is True
    assert second.sent is False and second.reason == "frequency_cap"
    assert len(bsp.sent) == 1  # cap held the 2nd step the same day


async def test_full_sequence_advances_and_completes_across_days():
    from datetime import timedelta

    bsp, scheduler = MockBSP(), FakeScheduler()
    seq = _sequence([{"offset_hours": 0, "text": "step 1"}, {"offset_hours": 24, "text": "step 2"}])
    contact, conversation = _contact(), _conversation()
    engine = _engine(bsp, scheduler, per_contact_cap=5)

    enrollment = engine.enroll(sequence=seq, contact=contact, conversation=conversation, now=T0)
    await engine.run_step(enrollment, sequence=seq, contact=contact, conversation=conversation, now=T0)
    assert enrollment.current_step == 1 and enrollment.state == "active"

    # Next day, refresh the window and fire step 2 -> sequence completes.
    day2 = T0 + timedelta(days=1)
    router.register_inbound(conversation, message_at=day2)
    last = await engine.run_step(enrollment, sequence=seq, contact=contact, conversation=conversation, now=day2)
    assert last.sent is True
    assert enrollment.state == "completed" and len(bsp.sent) == 2
