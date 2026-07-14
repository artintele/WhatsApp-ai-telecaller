"""Phase 6 action tools: payment link + location, both through the anti-ban gate.

Deterministic/offline: MockBSP + MOCK payment provider. Asserts the buy-intent path
produces a hosted link, "where are you" returns a location + maps link, both sends pass
through the gate, and no card data is ever handled.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.actions.payments import (
    MockPaymentProvider,
    StripeAdapter,
    build_payment_provider,
)
from app.actions.location import maps_url, resolve_location
from app.agent.tools import ToolContext, build_default_registry
from app.bsp.providers.mock import MockBSP
from app.utils.time_windows import utcnow, window_expiry

PROFILE = {"locations": [
    {"label": "HQ", "address": "1 MG Road, Bengaluru", "lat": 12.9716, "lng": 77.5946},
    {"label": "Branch", "address": "Koramangala", "lat": 12.93, "lng": 77.62},
]}


def _ctx(bsp, *, contactable=True, window_open=True, profile=PROFILE):
    contact = SimpleNamespace(id="c1", wa_id="+9190", is_opted_in=contactable, is_unsubscribed=not contactable)
    expiry = window_expiry(utcnow()) if window_open else None
    convo = SimpleNamespace(window_expires_at=expiry, state="open")
    return ToolContext(org_id="org-a", contact=contact, conversation=convo, bsp=bsp, profile=profile)


# --- payment link ------------------------------------------------------------

async def test_payment_link_tool_sends_hosted_link_via_gate():
    bsp = MockBSP()
    reg = build_default_registry(payment_provider=MockPaymentProvider())
    res = await reg.call("create_payment_link",
                         {"amount": 499900, "description": "AI course"}, _ctx(bsp))
    assert res.ok and res.data["disposition"] == "sent"
    assert res.data["url"].startswith("https://pay.mock.test/")
    # The link went out through the gate (recorded on the BSP as a normal text send).
    assert bsp.sent and bsp.sent[-1]["type"] == "text"
    assert "pay.mock.test" in bsp.sent[-1]["text"]


async def test_payment_link_suppressed_when_not_contactable():
    bsp = MockBSP()
    reg = build_default_registry(payment_provider=MockPaymentProvider())
    res = await reg.call("create_payment_link",
                         {"amount": 100, "description": "x"}, _ctx(bsp, contactable=False))
    assert not res.ok and res.data["disposition"] == "suppressed"
    assert res.data["blocked_by"] == "consent"
    assert not bsp.sent  # gate blocked the send


def test_no_card_data_accepted_by_payment_interface():
    # PCI scope is avoided by never *accepting* card data: assert no provider's
    # create_link signature takes a card/PAN/CVV/expiry parameter.
    import inspect

    from app.actions.payments import (
        MockPaymentProvider,
        PayUAdapter,
        RazorpayAdapter,
        StripeAdapter,
    )

    forbidden = {"card_number", "card", "pan", "cvv", "cvc", "expiry", "exp_month", "exp_year"}
    for cls in (MockPaymentProvider, RazorpayAdapter, StripeAdapter, PayUAdapter):
        params = set(inspect.signature(cls.create_link).parameters)
        assert not (params & forbidden), f"{cls.__name__} accepts card data: {params & forbidden}"
    # And the only fields the link object exposes are link/amount metadata.
    from app.actions.payments import PaymentLink
    assert not ({"card_number", "pan", "cvv"} & set(PaymentLink.__dataclass_fields__))


def test_payment_provider_factory_and_unknown():
    s = SimpleNamespace(stripe_api_key="sk_test")
    assert isinstance(build_payment_provider("stripe", s), StripeAdapter)
    assert build_payment_provider("mock", s).name == "mock"
    import pytest
    with pytest.raises(ValueError):
        build_payment_provider("bitcoin", s)


# --- location ----------------------------------------------------------------

async def test_location_tool_returns_pin_and_maps_link_via_gate():
    bsp = MockBSP()
    reg = build_default_registry(payment_provider=MockPaymentProvider())
    res = await reg.call("share_location", {}, _ctx(bsp))
    assert res.ok and "google.com/maps" in res.data["maps_url"]
    assert res.data["location_pin_sent"] is True
    types = [m["type"] for m in bsp.sent]
    assert "text" in types and "location" in types  # maps link text + native pin
    pin = next(m for m in bsp.sent if m["type"] == "location")
    assert pin["location"]["latitude"] == 12.9716


async def test_location_tool_picks_labelled_branch():
    bsp = MockBSP()
    reg = build_default_registry(payment_provider=MockPaymentProvider())
    await reg.call("share_location", {"label": "Branch"}, _ctx(bsp))
    pin = next(m for m in bsp.sent if m["type"] == "location")
    assert pin["location"]["name"] == "Branch"


async def test_location_outside_window_does_not_send_native_pin():
    bsp = MockBSP()
    reg = build_default_registry(payment_provider=MockPaymentProvider())
    # Window closed + no template -> gate suppresses the text send; no pin either.
    res = await reg.call("share_location", {}, _ctx(bsp, window_open=False))
    assert res.data["location_pin_sent"] is False


def test_resolve_location_and_maps_url_fallback():
    loc = resolve_location(PROFILE)
    assert loc.label == "HQ" and "12.9716" in loc.maps_url
    assert resolve_location({"locations": []}) is None
    assert "query=" in maps_url(address="1 MG Road")
