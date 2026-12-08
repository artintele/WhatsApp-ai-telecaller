"""Segmented, paced template broadcasts.

Pipeline: segment opted-in audience (scrub opt-outs/DND) -> send the approved
template to each recipient through the anti-ban gate (which rotates the number pool
and paces sends) -> on any contact whose WhatsApp number is cooling down, fall back
to SMS or the voice agent -> track per-campaign + per-template analytics, auto-pause
the campaign if the live block rate spikes, and alert on quality-rating drops.

Every send routes through ``gate.send_outbound`` (consent/window/quality/pacing/
template), so a single suppressed contact never breaks the campaign.

Phase: 3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.antiban.gate import Disposition, OutboundRequest, send_outbound
from app.services.consent import is_contactable
from app.utils.time_windows import utcnow

RUNNING, PAUSED, COMPLETED = "running", "paused", "completed"


# --- segmentation -----------------------------------------------------------


def segment_audience(
    contacts: list[Any], *, vertical: str | None = None, attributes: dict | None = None
) -> list[Any]:
    """Opted-in, not-unsubscribed contacts matching the segment (scrubs opt-outs/DND)."""
    out = []
    for contact in contacts:
        if not is_contactable(contact):  # excludes opt-out + DND (which set unsubscribed)
            continue
        if vertical and getattr(contact, "vertical", None) != vertical:
            continue
        if attributes:
            cattrs = getattr(contact, "attributes", None) or {}
            if not all(cattrs.get(k) == v for k, v in attributes.items()):
                continue
        out.append(contact)
    return out


# --- analytics --------------------------------------------------------------


@dataclass(slots=True)
class CampaignAnalytics:
    sent: int = 0
    delivered: int = 0
    read: int = 0
    blocked: int = 0
    reported: int = 0
    converted: int = 0
    fallback: int = 0
    per_template: dict[str, dict] = field(default_factory=dict)

    def _denom(self) -> int:
        return self.delivered + self.blocked + self.reported

    @property
    def delivery_rate(self) -> float:
        return self.delivered / self.sent if self.sent else 0.0

    @property
    def read_rate(self) -> float:
        return self.read / self.delivered if self.delivered else 0.0

    @property
    def block_rate(self) -> float:
        denom = self._denom()
        return self.blocked / denom if denom else 0.0

    @property
    def report_rate(self) -> float:
        denom = self._denom()
        return self.reported / denom if denom else 0.0

    @property
    def conversion_rate(self) -> float:
        return self.converted / self.sent if self.sent else 0.0


_COUNTERS = ("sent", "delivered", "read", "blocked", "reported", "converted", "fallback")


class AnalyticsStore:
    """In-memory campaign + per-template counters (prod reads messages/quality_events)."""

    def __init__(self) -> None:
        self._totals = {k: 0 for k in _COUNTERS}
        self._per_template: dict[str, dict[str, int]] = {}

    def record(self, event_type: str, *, template_id: str | None = None) -> None:
        if event_type not in self._totals:
            return
        self._totals[event_type] += 1
        if template_id is not None:
            row = self._per_template.setdefault(template_id, {k: 0 for k in _COUNTERS})
            row[event_type] += 1

    def snapshot(self) -> CampaignAnalytics:
        return CampaignAnalytics(per_template={k: dict(v) for k, v in self._per_template.items()},
                                 **self._totals)


# --- alerting ---------------------------------------------------------------


@runtime_checkable
class AlertSink(Protocol):
    def alert(self, message: str, *, level: str = "warning", context: dict | None = None) -> None: ...


class InMemoryAlertSink:
    def __init__(self) -> None:
        self.alerts: list[dict] = []

    def alert(self, message, *, level="warning", context=None) -> None:
        self.alerts.append({"message": message, "level": level, "context": context or {}})


# --- fallback channels ------------------------------------------------------


@runtime_checkable
class FallbackChannel(Protocol):
    async def send(self, contact: Any, *, template_name: str, language: str, reason: str) -> bool: ...


class FallbackRouter:
    """Switches a contact to SMS or the voice agent when WhatsApp is cooling down."""

    def __init__(self, *, sms: FallbackChannel | None = None, voice: FallbackChannel | None = None,
                 prefer: str = "sms") -> None:
        self._channels = {"sms": sms, "voice": voice}
        order = ["sms", "voice"] if prefer == "sms" else ["voice", "sms"]
        self._order = [c for c in order if self._channels.get(c) is not None]

    async def send(self, contact, *, template_name, language, reason) -> str | None:
        for name in self._order:
            channel = self._channels[name]
            if await channel.send(contact, template_name=template_name, language=language, reason=reason):
                return name
        return None


# --- engine -----------------------------------------------------------------


@dataclass(slots=True)
class CampaignThresholds:
    pause_block_rate: float = 0.05
    min_volume: int = 20


@dataclass(slots=True)
class RunSummary:
    total: int
    sent: int
    fallback: int
    skipped: int
    paused: bool


class BroadcastEngine:
    def __init__(
        self,
        *,
        bsp: Any,
        pacer: Any,
        analytics: AnalyticsStore | None = None,
        alerts: AlertSink | None = None,
        fallback: FallbackRouter | None = None,
        quality_watch: Any | None = None,
        thresholds: CampaignThresholds | None = None,
        logger: Any | None = None,
    ) -> None:
        self._bsp = bsp
        self._pacer = pacer
        self._analytics = analytics or AnalyticsStore()
        self._alerts = alerts
        self._fallback = fallback
        self._quality_watch = quality_watch
        self._thresholds = thresholds or CampaignThresholds()
        self._logger = logger

    def analytics(self) -> CampaignAnalytics:
        return self._analytics.snapshot()

    def _alert(self, message: str, *, level: str = "warning", context: dict | None = None) -> None:
        if self._alerts is not None:
            self._alerts.alert(message, level=level, context=context)

    async def send_one(self, broadcast: Any, contact: Any, *, template_name: str,
                       language: str, components: list[dict] | None = None,
                       now: datetime | None = None) -> str:
        req = OutboundRequest(
            contact=contact, conversation=None, intent="broadcast",
            template_name=template_name, template_language=language, components=components, now=now,
        )
        result = await send_outbound(
            req, bsp=self._bsp, pacer=self._pacer, quality_watch=self._quality_watch, logger=self._logger
        )
        if result.disposition is Disposition.SENT:
            self._analytics.record("sent", template_id=template_name)
            broadcast.sent_count = (broadcast.sent_count or 0) + 1
            return "sent"

        # Number cooling down (no eligible number / unhealthy) -> fallback channel.
        if result.blocked_by in ("pacing", "quality") and self._fallback is not None:
            channel = await self._fallback.send(
                contact, template_name=template_name, language=language, reason=result.blocked_by
            )
            if channel:
                self._analytics.record("fallback", template_id=template_name)
                return f"fallback:{channel}"
        return "skipped"

    async def run(self, broadcast: Any, contacts: list[Any], *, template_name: str,
                  language: str, components: list[dict] | None = None, batch_size: int = 50,
                  now: datetime | None = None) -> RunSummary:
        now = now or utcnow()
        audience = segment_audience(
            contacts, vertical=broadcast.vertical, attributes=(broadcast.segment or {}).get("attributes")
        )
        broadcast.status = RUNNING
        broadcast.started_at = now
        broadcast.total_recipients = len(audience)

        sent = fallback = skipped = 0
        for contact in audience:
            if broadcast.status != RUNNING:  # auto-paused mid-run
                break
            outcome = await self.send_one(
                broadcast, contact, template_name=template_name, language=language,
                components=components, now=now,
            )
            if outcome == "sent":
                sent += 1
            elif outcome.startswith("fallback"):
                fallback += 1
            else:
                skipped += 1

        if broadcast.status == RUNNING:
            broadcast.status = COMPLETED
            broadcast.completed_at = now
        return RunSummary(total=len(audience), sent=sent, fallback=fallback, skipped=skipped,
                          paused=broadcast.status == PAUSED)

    # --- feedback / safety --------------------------------------------------

    def record_feedback(self, broadcast: Any, event_type: str, *, template_id: str | None = None,
                        count: int = 1) -> str:
        """Ingest delivered/read/blocked/reported signals; auto-pause on a block spike."""
        for _ in range(count):
            self._analytics.record(event_type, template_id=template_id)
            if event_type == "delivered":
                broadcast.delivered_count = (broadcast.delivered_count or 0) + 1
        self._check_block_spike(broadcast)
        return broadcast.status

    def record_conversion(self, broadcast: Any, *, template_id: str | None = None) -> None:
        self._analytics.record("converted", template_id=template_id)

    def _check_block_spike(self, broadcast: Any) -> bool:
        a = self._analytics.snapshot()
        denom = a.delivered + a.blocked + a.reported
        if denom >= self._thresholds.min_volume and a.block_rate >= self._thresholds.pause_block_rate:
            if broadcast.status == RUNNING:
                broadcast.status = PAUSED
                self._alert(
                    f"Broadcast '{broadcast.name}' auto-paused: block rate {a.block_rate:.0%}",
                    level="critical",
                    context={"block_rate": a.block_rate, "blocked": a.blocked},
                )
            return True
        return False

    def alert_on_quality_drop(self, number: Any, *, previous: str | None = None) -> bool:
        """Emit an alert when a number's quality rating drops to YELLOW/RED."""
        rating = number.quality_rating
        if rating in ("YELLOW", "RED") and rating != previous:
            self._alert(
                f"Number {getattr(number, 'phone_number_id', '?')} quality dropped to {rating}",
                level="critical" if rating == "RED" else "warning",
            )
            return True
        return False
