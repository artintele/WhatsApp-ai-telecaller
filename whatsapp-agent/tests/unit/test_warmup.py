"""Tests for the warm-up state machine, circuit breaker, and pacer."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app.antiban import pacing, quality_watch as qw
from app.antiban.pacing import WarmupPacer
from app.antiban.quality_watch import (
    CircuitAction,
    InMemoryQualityRepository,
    SignalRates,
    evaluate,
    ingest_signal,
    poll_number,
)
from app.bsp.base import MessagingTier, QualityRating
from app.bsp.providers.mock import MockBSP

T0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)  # 10:00 -> inside send window


def _number(**kw):
    from app.db.models.number import Number

    defaults = dict(
        id=uuid.uuid4(), phone_number_id="pn1", display_phone="+919812345678",
        status="active", quality_rating="GREEN", messaging_limit_tier="TIER_1K", daily_send_cap=1000,
    )
    defaults.update(kw)
    return Number(**defaults)


# --- warm-up state machine --------------------------------------------------

def test_warmup_ramps_one_rung_per_green_day():
    num = _number(status="warming", quality_rating="GREEN", messaging_limit_tier="TIER_1K",
                  daily_send_cap=None, warmup_started_at=None)
    pacing.advance_warmup(num, now=T0)
    assert num.status == "warming" and num.daily_send_cap == 50

    pacing.advance_warmup(num, now=T0 + timedelta(days=1))
    assert num.daily_send_cap == 250

    pacing.advance_warmup(num, now=T0 + timedelta(days=2))
    # Top rung + tier >= TIER_1K -> graduate to ACTIVE at the tier cap.
    assert num.status == "active" and num.daily_send_cap == 1000


def test_active_cap_tracks_tier_climb():
    num = _number(status="active", messaging_limit_tier="TIER_10K", warmup_started_at=T0)
    pacing.advance_warmup(num, now=T0 + timedelta(days=5))
    assert num.daily_send_cap == 10000


def test_yellow_freezes_ramp():
    num = _number(status="warming", quality_rating="YELLOW", daily_send_cap=250, warmup_started_at=T0)
    pacing.advance_warmup(num, now=T0 + timedelta(days=2))
    assert num.daily_send_cap == 250  # no advance while not GREEN


# --- circuit breaker: the check ---------------------------------------------

async def test_quality_dip_pauses_number_via_poll():
    num = _number(status="active", quality_rating="GREEN", daily_send_cap=1000)
    repo = InMemoryQualityRepository()
    bsp = MockBSP(quality_rating=QualityRating.RED, messaging_tier=MessagingTier.TIER_1K)

    action = await poll_number(num, bsp=bsp, repo=repo)

    assert action is CircuitAction.PAUSE
    assert num.status == "paused" and num.daily_send_cap == 0
    assert any(e["event_type"] == "quality_update" and e["new"] == "paused" for e in repo.events)


def test_high_block_rate_pauses_via_feedback():
    num = _number(status="active", quality_rating="GREEN", daily_send_cap=1000)
    repo = InMemoryQualityRepository()
    repo.set_rates(num.id, SignalRates(sent=100, delivered=85, blocked=15))  # 15% block rate

    action = ingest_signal(num, "blocked", repo=repo)

    assert action is CircuitAction.PAUSE and num.status == "paused"


def test_yellow_throttles_cap():
    num = _number(status="active", quality_rating="YELLOW", daily_send_cap=1000)
    assert evaluate(num, SignalRates()) is CircuitAction.THROTTLE
    qw.apply_action(num, CircuitAction.THROTTLE)
    assert num.daily_send_cap == 500 and num.status == "active"


def test_resume_from_pause_reenters_warmup():
    num = _number(status="paused", quality_rating="GREEN", daily_send_cap=0)
    assert evaluate(num, SignalRates()) is CircuitAction.RESUME
    qw.apply_action(num, CircuitAction.RESUME)
    assert num.status == "warming" and num.daily_send_cap == 50


# --- pacer: send window + caps ----------------------------------------------

def test_pacer_enforces_send_window():
    num = _number(daily_send_cap=1000)
    pacer = WarmupPacer(numbers=[num], per_contact_cap=5)
    assert pacer.acquire("c1", now=T0).allowed is True             # 10:00 ok
    night = T0.replace(hour=22)
    assert pacer.acquire("c2", now=night).reason == "outside_send_window"
    assert pacer.acquire("c3", now=T0.replace(hour=21)).allowed is False  # 21:00 exclusive


def test_pacer_respects_per_number_daily_cap():
    num = _number(daily_send_cap=1)
    pacer = WarmupPacer(numbers=[num], per_contact_cap=10)
    assert pacer.acquire("c1", now=T0).allowed is True
    second = pacer.acquire("c2", now=T0)
    assert second.allowed is False and second.reason == "no_available_number"


def test_pacer_skips_paused_number():
    num = _number(status="paused", daily_send_cap=0)
    pacer = WarmupPacer(numbers=[num], per_contact_cap=10)
    assert pacer.acquire("c1", now=T0).reason == "no_available_number"
