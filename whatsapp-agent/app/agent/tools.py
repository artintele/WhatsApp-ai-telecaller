"""Tool registry + the payment-link and location action tools.

Each tool's ``run`` does its work and, when it messages the customer, routes the send
through ``app.antiban.gate.send_outbound`` — so consent / 24h window / quality / pacing /
template hygiene all apply, exactly like any other outbound message. No tool bypasses
the gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.antiban.gate import OutboundRequest, send_outbound
from app.actions.location import location_text, resolve_location
from app.actions.payments import PaymentProvider


@dataclass(slots=True)
class ToolContext:
    org_id: str                 # every tool runs inside an org
    contact: Any = None         # Contact ORM (wa_id, consent flags)
    conversation: Any = None    # Conversation ORM (24h window)
    bsp: Any = None             # BSP transport for gated sends
    quality_watch: Any = None
    profile: dict | None = None  # the org's business_profile


@dataclass(slots=True)
class ToolResult:
    ok: bool
    content: str                # short natural-language summary of what happened
    data: dict = field(default_factory=dict)


@runtime_checkable
class Tool(Protocol):
    name: str
    description: str
    parameters: dict
    async def run(self, args: dict, ctx: ToolContext) -> ToolResult: ...


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    async def call(self, name: str, args: dict, ctx: ToolContext) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(False, f"unknown tool {name!r}")
        return await tool.run(args, ctx)


# --- payment link ------------------------------------------------------------

class PaymentLinkTool:
    name = "create_payment_link"
    description = ("Generate a hosted payment link for the customer and send it. "
                   "Use on clear buy-intent. Never asks for card details.")
    parameters = {
        "type": "object",
        "properties": {
            "amount": {"type": "integer", "description": "Amount in minor units (paise/cents)"},
            "currency": {"type": "string", "default": "INR"},
            "description": {"type": "string", "description": "What the payment is for"},
        },
        "required": ["amount", "description"],
    }

    def __init__(self, provider: PaymentProvider) -> None:
        self._provider = provider

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        amount = int(args["amount"])
        currency = args.get("currency", "INR")
        description = args["description"]
        reference = f"{ctx.org_id}-{getattr(ctx.contact, 'id', 'anon')}-{amount}"
        link = await self._provider.create_link(
            amount=amount, currency=currency, description=description, reference=reference)
        # Send the link through the gate, like any other outbound message.
        msg = f"Here's your secure payment link for {description}: {link.url}"
        gate = await send_outbound(
            OutboundRequest(contact=ctx.contact, conversation=ctx.conversation,
                            intent="payment", text=msg, now=None),
            bsp=ctx.bsp, quality_watch=ctx.quality_watch)
        return ToolResult(
            ok=gate.disposition.value == "sent",
            content=f"payment link {link.url} ({gate.disposition.value})",
            data={"url": link.url, "provider": link.provider, "amount": amount,
                  "currency": currency, "disposition": gate.disposition.value,
                  "blocked_by": gate.blocked_by},
        )


# --- location ----------------------------------------------------------------

class LocationTool:
    name = "share_location"
    description = ("Reply with the business location: a WhatsApp location pin plus a "
                   "Google Maps link. Use when the customer asks where the business is.")
    parameters = {
        "type": "object",
        "properties": {"label": {"type": "string", "description": "Which location, if multiple"}},
        "required": [],
    }

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        loc = resolve_location(ctx.profile or {}, label=args.get("label"))
        if loc is None:
            return ToolResult(False, "no business location configured")

        payload = loc.to_location_payload()
        text = location_text(loc)
        # Always send the address + maps link as text through the gate.
        gate = await send_outbound(
            OutboundRequest(contact=ctx.contact, conversation=ctx.conversation,
                            intent="location", text=text, now=None),
            bsp=ctx.bsp, quality_watch=ctx.quality_watch)
        sent_pin = False
        # If we have coordinates and the text send passed the gate (window open, etc.),
        # also send the native location pin through the same gate.
        if payload is not None and gate.disposition.value == "sent":
            pin = await send_outbound(
                OutboundRequest(contact=ctx.contact, conversation=ctx.conversation,
                                intent="location", location=payload, now=None),
                bsp=ctx.bsp, quality_watch=ctx.quality_watch)
            sent_pin = pin.disposition.value == "sent"
        return ToolResult(
            ok=gate.disposition.value == "sent",
            content=f"location {loc.label} ({gate.disposition.value})",
            data={"maps_url": loc.maps_url, "disposition": gate.disposition.value,
                  "location_pin_sent": sent_pin, "blocked_by": gate.blocked_by},
        )


def build_default_registry(*, payment_provider: PaymentProvider) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(PaymentLinkTool(payment_provider))
    reg.register(LocationTool())
    return reg
