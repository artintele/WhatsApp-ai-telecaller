"""Outbound gauntlet: the single path every outbound message passes through.

Order (fail-closed, short-circuits on first failure):

    consent_gate -> window_gate -> quality_watch -> pacing -> template_hygiene -> send

The BSP send call is reached ONLY if all five stages pass. Any failure suppresses
the message: it is logged and returned as a structured ``GateResult`` with the
blocking stage — it is never sent.

quality_watch and pacing are injected via Protocols (``QualityWatch`` / ``Pacer``)
and default to conservative Phase-1 stubs (one healthy GREEN number, low caps).
Stage modules are imported lazily inside ``send_outbound`` so this module's
top-level imports nothing from ``app.antiban`` (no import cycle).

Phase: 1.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

from app.bsp.base import BSP, SendResult
from app.services.conversation_router import SendMode

if TYPE_CHECKING:
    from app.antiban.pacing import Pacer
    from app.antiban.quality_watch import QualityWatch

_log = logging.getLogger("antiban.gate")


class Disposition(str, Enum):
    SENT = "sent"
    SUPPRESSED = "suppressed"
    FAILED = "failed"


@dataclass(slots=True)
class OutboundRequest:
    contact: Any  # Contact ORM (is_opted_in / is_unsubscribed / wa_id)
    conversation: Any  # Conversation ORM (window_expires_at)
    intent: str = "reply"
    text: str | None = None
    template_name: str | None = None
    template_language: str | None = None
    components: list[dict] | None = None
    location: dict | None = None  # {latitude, longitude, name?, address?} -> native location send
    now: datetime | None = None


@dataclass(slots=True)
class StageResult:
    stage: str
    passed: bool
    reason: str
    data: dict = field(default_factory=dict)


@dataclass(slots=True)
class GateResult:
    disposition: Disposition
    reason: str
    blocked_by: str | None = None
    send_mode: SendMode | None = None
    number: str | None = None
    send_result: SendResult | None = None
    stages: list[StageResult] = field(default_factory=list)


def _suppress(
    req: OutboundRequest,
    blocking: StageResult,
    stages: list[StageResult],
    logger: logging.Logger,
    *,
    send_mode: SendMode | None = None,
    number: str | None = None,
) -> GateResult:
    logger.warning(
        "outbound.suppressed stage=%s reason=%s contact=%s",
        blocking.stage,
        blocking.reason,
        getattr(req.contact, "wa_id", "?"),
    )
    return GateResult(
        disposition=Disposition.SUPPRESSED,
        reason=blocking.reason,
        blocked_by=blocking.stage,
        send_mode=send_mode,
        number=number,
        stages=stages,
    )


async def send_outbound(
    req: OutboundRequest,
    *,
    bsp: BSP,
    quality_watch: "QualityWatch | None" = None,
    pacer: "Pacer | None" = None,
    logger: logging.Logger | None = None,
) -> GateResult:
    """Run the outbound gauntlet and send via the BSP iff every stage passes."""
    from app.antiban import consent_gate, pacing, quality_watch as quality_watch_mod
    from app.antiban import template_hygiene, window_gate
    from app.antiban.pacing import StubPacer
    from app.antiban.quality_watch import StubQualityWatch

    log = logger or _log
    watch = quality_watch or StubQualityWatch()
    pace = pacer or StubPacer()
    stages: list[StageResult] = []

    # [1] consent
    r = consent_gate.check(req)
    stages.append(r)
    if not r.passed:
        return _suppress(req, r, stages, log)

    # [2] window -> send_mode
    r = window_gate.evaluate(req)
    stages.append(r)
    send_mode: SendMode = r.data.get("send_mode")
    if not r.passed:
        return _suppress(req, r, stages, log, send_mode=send_mode)

    # [3] quality
    r = quality_watch_mod.check(watch)
    stages.append(r)
    number = r.data.get("number_id")
    if not r.passed:
        return _suppress(req, r, stages, log, send_mode=send_mode, number=number)

    # [4] pacing (reserves the number)
    r = pacing.check(pace, req)
    stages.append(r)
    number = r.data.get("number_id") or number
    if not r.passed:
        return _suppress(req, r, stages, log, send_mode=send_mode, number=number)

    # [5] template hygiene
    r = template_hygiene.check(req, send_mode)
    stages.append(r)
    if not r.passed:
        return _suppress(req, r, stages, log, send_mode=send_mode, number=number)

    # All gates passed -> send.
    to = req.contact.wa_id
    if send_mode is SendMode.TEMPLATE:
        send_result = await bsp.send_template(
            to=to,
            template_name=req.template_name,
            language=req.template_language,
            components=req.components,
        )
    elif req.location is not None:
        # Native location message (freeform-class; only reached in-window).
        send_result = await bsp.send_location(to=to, **req.location)
    else:
        send_result = await bsp.send_freeform(to=to, text=req.text or "")

    log.info(
        "outbound.sent mode=%s contact=%s number=%s wamid=%s",
        send_mode.value if send_mode else "?",
        to,
        number,
        send_result.message_id,
    )
    return GateResult(
        disposition=Disposition.SENT,
        reason="all gates passed",
        send_mode=send_mode,
        number=number,
        send_result=send_result,
        stages=stages,
    )
