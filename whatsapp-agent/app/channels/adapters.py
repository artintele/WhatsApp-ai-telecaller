"""Concrete channel adapters: WhatsApp (via the anti-ban gate), SMS, and voice.

Each adapter wraps exactly one transport and declares its ``ChannelCapability``.
External transports (SMS gateway, voice/telephony) sit behind Protocols with MOCK
doubles so the suite stays deterministic and offline; real impls speak HTTP and are
selected by config + env (never hard-coded credentials).

The WhatsApp adapter deliberately delegates to ``app.antiban.gate.send_outbound`` —
the single safe send path — so consent / 24h window / quality / pacing / template
hygiene are all still enforced even when delivery is chosen by the cross-channel
policy. SMS and voice are out-of-band of the WhatsApp window, so they don't replay
the WhatsApp gate; the policy is responsible for only choosing them when appropriate.

Phase: 5 (Stage 2 — Wedge B).
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from app.channels.base import (
    Channel,
    ChannelCapability,
    DeliveryRequest,
    DeliveryResult,
    disclosure_prefix,
)

# --- WhatsApp ----------------------------------------------------------------

WHATSAPP_CAPABILITY = ChannelCapability(
    channel=Channel.WHATSAPP,
    rich_media=True,
    supports_freeform=True,
    supports_template=True,
    requires_open_window=True,
    intrusiveness=2,
    relative_cost=1.0,
)


class WhatsAppAdapter:
    """Delivers through the anti-ban gate so every WhatsApp send stays governed."""

    def __init__(self, bsp: Any, *, quality_watch: Any = None, pacer: Any = None) -> None:
        self._bsp = bsp
        self._quality_watch = quality_watch
        self._pacer = pacer

    @property
    def channel(self) -> Channel:
        return Channel.WHATSAPP

    @property
    def capability(self) -> ChannelCapability:
        return WHATSAPP_CAPABILITY

    async def deliver(self, req: DeliveryRequest) -> DeliveryResult:
        from app.antiban.gate import Disposition, OutboundRequest, send_outbound

        gate_req = OutboundRequest(
            contact=req.contact,
            conversation=req.conversation,
            intent=req.intent,
            text=req.text,
            template_name=req.template_name,
            template_language=req.template_language,
            components=req.components,
            now=req.now,
        )
        result = await send_outbound(
            gate_req, bsp=self._bsp, quality_watch=self._quality_watch, pacer=self._pacer
        )
        status = {
            Disposition.SENT: "sent",
            Disposition.SUPPRESSED: "suppressed",
            Disposition.FAILED: "failed",
        }[result.disposition]
        return DeliveryResult(
            channel=Channel.WHATSAPP,
            provider=getattr(self._bsp, "provider_name", "whatsapp"),
            status=status,
            message_id=result.send_result.message_id if result.send_result else None,
            detail=result.reason,
            raw={"blocked_by": result.blocked_by, "number": result.number,
                 "send_mode": result.send_mode.value if result.send_mode else None},
        )


# --- SMS ---------------------------------------------------------------------

SMS_CAPABILITY = ChannelCapability(
    channel=Channel.SMS,
    rich_media=False,
    supports_freeform=True,
    supports_template=False,
    requires_open_window=False,  # SMS has no 24h-window rule
    intrusiveness=2,
    relative_cost=2.0,
)


@runtime_checkable
class SmsTransport(Protocol):
    async def send_sms(self, *, to: str, text: str) -> dict: ...


class MockSmsTransport:
    """Deterministic in-memory SMS gateway for dev/tests (no network, no creds)."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self._counter = 0

    async def send_sms(self, *, to: str, text: str) -> dict:
        self._counter += 1
        record = {"id": f"sms-{self._counter:06d}", "to": to, "text": text, "status": "sent"}
        self.sent.append(record)
        return record


class SmsAdapter:
    """Always-on transactional fallback. No window rules; lowest engagement."""

    def __init__(self, transport: SmsTransport, *, org_name: str | None = None) -> None:
        self._transport = transport
        self._org_name = org_name

    @property
    def channel(self) -> Channel:
        return Channel.SMS

    @property
    def capability(self) -> ChannelCapability:
        return SMS_CAPABILITY

    async def deliver(self, req: DeliveryRequest) -> DeliveryResult:
        text = req.text or ""
        if req.disclose_ai:
            text = disclosure_prefix(self._org_name) + text
        record = await self._transport.send_sms(to=req.to, text=text)
        return DeliveryResult(
            channel=Channel.SMS,
            provider=getattr(self._transport, "provider_name", "sms"),
            status=record.get("status", "sent"),
            message_id=record.get("id"),
            detail="sms delivered",
            raw=record,
        )


# --- Voice -------------------------------------------------------------------

VOICE_CAPABILITY = ChannelCapability(
    channel=Channel.VOICE,
    rich_media=False,
    supports_freeform=True,
    supports_template=False,
    requires_open_window=False,
    intrusiveness=5,  # a ringing phone — reserve for escalation / high intent
    relative_cost=5.0,
)


@runtime_checkable
class VoiceTransport(Protocol):
    async def place_call(self, *, to: str, script: str) -> dict: ...


class MockVoiceTransport:
    """Deterministic in-memory telephony for dev/tests."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._counter = 0

    async def place_call(self, *, to: str, script: str) -> dict:
        self._counter += 1
        record = {"id": f"voice-{self._counter:06d}", "to": to, "script": script, "status": "queued"}
        self.calls.append(record)
        return record


class VoiceAdapter:
    """Highest-touch channel: synthesized, disclosed-AI call. Expensive + intrusive."""

    def __init__(self, transport: VoiceTransport, *, org_name: str | None = None) -> None:
        self._transport = transport
        self._org_name = org_name

    @property
    def channel(self) -> Channel:
        return Channel.VOICE

    @property
    def capability(self) -> ChannelCapability:
        return VOICE_CAPABILITY

    async def deliver(self, req: DeliveryRequest) -> DeliveryResult:
        script = req.text or ""
        if req.disclose_ai:
            script = disclosure_prefix(self._org_name) + script
        record = await self._transport.place_call(to=req.to, script=script)
        return DeliveryResult(
            channel=Channel.VOICE,
            provider=getattr(self._transport, "provider_name", "voice"),
            status=record.get("status", "queued"),
            message_id=record.get("id"),
            detail="voice call placed",
            raw=record,
        )
