"""Channel orchestrator — gather signals, pick a channel, deliver (with fallback).

This is the seam where "one brain, many channels" becomes one call. It:

  1. classifies the inbound text (emotion / intent / escalate),
  2. reads consent (contactable), the 24h window (``plan_outbound``), and WhatsApp
     reputation (``QualityWatch``) to build a :class:`ChannelContext`,
  3. asks the :class:`ChannelSelectionPolicy` for a ranked decision,
  4. delivers through the chosen adapter — and, if that delivery is *suppressed*
     by the WhatsApp gate at the last moment, walks the ranked list to the next
     eligible non-WhatsApp channel so a cooling number degrades gracefully instead
     of dropping the message.

Everything external is injected (adapters, quality_watch) and defaults to MOCK
doubles, so the whole flow is deterministic and offline in tests.

Phase: 5 (Stage 2 — Wedge B).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.channels.base import Channel, ChannelAdapter, DeliveryRequest, DeliveryResult
from app.channels.policy import ChannelContext, ChannelDecision, ChannelSelectionPolicy
from app.rag.classify import classify
from app.services.consent import is_contactable
from app.services.conversation_router import plan_outbound


@dataclass(slots=True)
class OrchestrationResult:
    decision: ChannelDecision
    delivery: DeliveryResult | None
    attempts: list[DeliveryResult]


class ChannelOrchestrator:
    def __init__(
        self,
        adapters: dict[Channel, ChannelAdapter],
        *,
        policy: ChannelSelectionPolicy | None = None,
        quality_watch: Any = None,
    ) -> None:
        self._adapters = dict(adapters)
        self._policy = policy or ChannelSelectionPolicy()
        self._quality_watch = quality_watch

    @property
    def available(self) -> frozenset[Channel]:
        return frozenset(self._adapters)

    def build_context(
        self,
        *,
        org_id: str,
        contact: Any,
        conversation: Any,
        text: str | None = None,
        has_template: bool = False,
        now: Any = None,
    ) -> ChannelContext:
        cls = classify(text)
        window_open = plan_outbound(conversation, now=now).window_open if conversation is not None else False
        healthy = True
        quality = "GREEN"
        if self._quality_watch is not None:
            healthy = self._quality_watch.is_healthy()
            quality = self._quality_watch.current().quality.value
        return ChannelContext(
            org_id=org_id,
            contactable=is_contactable(contact),
            available=self.available,
            whatsapp_window_open=window_open,
            whatsapp_healthy=healthy,
            whatsapp_quality=quality,
            has_template=has_template,
            emotion=cls.emotion.value,
            intent=cls.intent,
            escalate=cls.escalate,
        )

    async def orchestrate(
        self,
        *,
        org_id: str,
        contact: Any,
        conversation: Any,
        text: str | None = None,
        template_name: str | None = None,
        template_language: str | None = None,
        components: list[dict] | None = None,
        has_template: bool = False,
        now: Any = None,
    ) -> OrchestrationResult:
        ctx = self.build_context(
            org_id=org_id, contact=contact, conversation=conversation,
            text=text, has_template=has_template or bool(template_name), now=now,
        )
        decision = self._policy.select(ctx)
        if decision.channel is None:
            return OrchestrationResult(decision=decision, delivery=None, attempts=[])

        # Try the chosen channel, then degrade down the ranked list if a WhatsApp
        # delivery is suppressed at the gate (e.g. number paused between decision
        # and send) — never silently drop.
        order = [decision.channel] + [
            r.channel for r in decision.ranked
            if r.channel is not decision.channel and r.score > 0
        ]
        attempts: list[DeliveryResult] = []
        for channel in order:
            adapter = self._adapters.get(channel)
            if adapter is None:
                continue
            req = DeliveryRequest(
                to=getattr(contact, "wa_id", "") or getattr(contact, "phone", ""),
                text=text,
                intent=ctx.intent,
                template_name=template_name,
                template_language=template_language,
                components=components,
                contact=contact,
                conversation=conversation,
                now=now,
            )
            result = await adapter.deliver(req)
            attempts.append(result)
            if result.ok:
                return OrchestrationResult(decision=decision, delivery=result, attempts=attempts)

        return OrchestrationResult(decision=decision, delivery=attempts[-1] if attempts else None,
                                   attempts=attempts)
