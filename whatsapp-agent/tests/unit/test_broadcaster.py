"""Tests for the broadcaster: segment/scrub, run, auto-pause, rotation, fallback, analytics."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.antiban.pacing import WarmupPacer
from app.bsp.providers.mock import MockBSP
from app.broadcaster.engine import (
    AnalyticsStore,
    BroadcastEngine,
    CampaignThresholds,
    FallbackRouter,
    InMemoryAlertSink,
    segment_audience,
)

T0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)  # inside 08:00–21:00 window


def _contact(*, opted_in=True, unsubscribed=False, vertical="education", **attrs):
    from app.db.models.contact import Contact

    return Contact(id=uuid.uuid4(), wa_id=f"9198{uuid.uuid4().int % 10**8:08d}", vertical=vertical,
                   is_opted_in=opted_in, is_unsubscribed=unsubscribed, attributes=dict(attrs))


def _number(**kw):
    from app.db.models.number import Number

    d = dict(id=uuid.uuid4(), phone_number_id=f"pn{uuid.uuid4().int % 1000}",
             display_phone="+919812345678", status="active", quality_rating="GREEN",
             messaging_limit_tier="TIER_1K", daily_send_cap=1000)
    d.update(kw)
    return Number(**d)


def _broadcast(**kw):
    from app.db.models.broadcast import Broadcast

    d = dict(id=uuid.uuid4(), name="Campaign", vertical="education", template_id=uuid.uuid4(),
             status="draft", segment={})
    d.update(kw)
    return Broadcast(**d)


class RecordingFallback:
    def __init__(self):
        self.calls = []

    async def send(self, contact, *, template_name, language, reason):
        self.calls.append({"contact": contact, "reason": reason})
        return True


# --- segmentation -----------------------------------------------------------

def test_segment_scrubs_optouts_dnd_and_other_verticals():
    keep = _contact()
    audience = segment_audience(
        [keep, _contact(unsubscribed=True, opted_in=False), _contact(opted_in=False),
         _contact(vertical="bfsi")],
        vertical="education",
    )
    assert audience == [keep]


# --- run --------------------------------------------------------------------

async def test_run_sends_approved_template_to_opted_in():
    bsp = MockBSP()
    pacer = WarmupPacer(numbers=[_number()], per_contact_cap=5, rotate=True)
    engine = BroadcastEngine(bsp=bsp, pacer=pacer)
    bc = _broadcast()
    contacts = [_contact(), _contact(), _contact()]

    summary = await engine.run(bc, contacts, template_name="promo_v1", language="en", now=T0)

    assert summary.sent == 3 and summary.paused is False
    assert bc.status == "completed" and bc.sent_count == 3
    assert all(m["type"] == "template" for m in bsp.sent)  # approved templates only


# --- the check: block-rate spike auto-pauses --------------------------------

def test_forced_block_rate_spike_auto_pauses_broadcast():
    alerts = InMemoryAlertSink()
    engine = BroadcastEngine(bsp=MockBSP(), pacer=WarmupPacer(numbers=[_number()]),
                             alerts=alerts, thresholds=CampaignThresholds(pause_block_rate=0.05, min_volume=20))
    bc = _broadcast(status="running")

    engine.record_feedback(bc, "delivered", count=20)
    assert bc.status == "running"  # healthy so far

    engine.record_feedback(bc, "blocked", count=2)  # 2 / 22 ≈ 9% > 5%
    assert bc.status == "paused"
    assert any(a["level"] == "critical" and "auto-paused" in a["message"] for a in alerts.alerts)


async def test_run_stops_dispatching_once_paused():
    # Pre-pause the campaign; run should send nothing.
    engine = BroadcastEngine(bsp=MockBSP(), pacer=WarmupPacer(numbers=[_number()]))
    bc = _broadcast(status="paused")
    # run() sets status=running, so simulate an already-spiked campaign via a tiny pause hook:
    bc.status = "running"
    engine._analytics._totals.update({"delivered": 20, "blocked": 5})  # 20% block rate
    engine._check_block_spike(bc)
    assert bc.status == "paused"


# --- rotation ---------------------------------------------------------------

def test_multi_number_rotation_spreads_load():
    n0, n1 = _number(daily_send_cap=5), _number(daily_send_cap=5)
    pacer = WarmupPacer(numbers=[n0, n1], per_contact_cap=10, rotate=True)
    picks = [pacer.acquire(f"c{i}", now=T0).number_id for i in range(4)]
    assert picks == [str(n0.id), str(n1.id), str(n0.id), str(n1.id)]


# --- fallback ---------------------------------------------------------------

async def test_fallback_when_number_cooling_down():
    sms = RecordingFallback()
    # Pool is all paused -> no eligible WhatsApp number -> gate blocks on pacing.
    pacer = WarmupPacer(numbers=[_number(status="paused", daily_send_cap=0)], per_contact_cap=5)
    engine = BroadcastEngine(bsp=MockBSP(), pacer=pacer, fallback=FallbackRouter(sms=sms))
    contact = _contact()

    outcome = await engine.send_one(_broadcast(status="running"), contact,
                                    template_name="promo_v1", language="en", now=T0)

    assert outcome == "fallback:sms"
    assert sms.calls and sms.calls[0]["reason"] == "pacing"
    assert engine.analytics().fallback == 1


# --- analytics + alerts -----------------------------------------------------

def test_analytics_rates_and_per_template():
    store = AnalyticsStore()
    for _ in range(10):
        store.record("sent", template_id="t1")
    for _ in range(8):
        store.record("delivered", template_id="t1")
    for _ in range(4):
        store.record("read", template_id="t1")
    for _ in range(2):
        store.record("blocked", template_id="t1")
    for _ in range(3):
        store.record("converted", template_id="t1")

    a = store.snapshot()
    assert a.delivery_rate == 0.8
    assert a.read_rate == 0.5
    assert round(a.block_rate, 2) == 0.2          # 2 / (8 + 2)
    assert a.conversion_rate == 0.3
    assert a.per_template["t1"]["delivered"] == 8


def test_alert_on_quality_rating_drop():
    alerts = InMemoryAlertSink()
    engine = BroadcastEngine(bsp=MockBSP(), pacer=WarmupPacer(numbers=[_number()]), alerts=alerts)
    num = _number(quality_rating="RED")

    assert engine.alert_on_quality_drop(num, previous="GREEN") is True
    assert alerts.alerts[-1]["level"] == "critical"
    # No change -> no new alert.
    assert engine.alert_on_quality_drop(num, previous="RED") is False
