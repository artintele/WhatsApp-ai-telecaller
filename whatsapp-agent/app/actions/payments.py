"""Payment links behind a provider-agnostic interface (Razorpay / Stripe / PayU).

We generate **hosted payment links only** — the customer pays on the provider's page.
This service never receives, processes, transmits, or stores card/PAN/CVV data, so it
stays entirely out of PCI-DSS scope. Provider keys come from env; the org's configured
provider is chosen at call time. Adapters speak HTTP via httpx (lazy); a MOCK adapter
keeps the suite deterministic and offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

RAZORPAY, STRIPE, PAYU, MOCK = "razorpay", "stripe", "payu", "mock"


@dataclass(slots=True)
class PaymentLink:
    url: str
    id: str
    provider: str
    amount: int                 # minor units (paise/cents)
    currency: str
    raw: dict = field(default_factory=dict)


@runtime_checkable
class PaymentProvider(Protocol):
    name: str
    async def create_link(self, *, amount: int, currency: str, description: str,
                          reference: str, customer: dict | None = None) -> PaymentLink: ...


class MockPaymentProvider:
    """Deterministic hosted-link generator for dev/tests. No network, no card data."""

    name = MOCK

    def __init__(self) -> None:
        self._n = 0

    async def create_link(self, *, amount, currency, description, reference, customer=None) -> PaymentLink:
        self._n += 1
        pid = f"mock_plink_{self._n:06d}"
        return PaymentLink(url=f"https://pay.mock.test/{reference}", id=pid, provider=MOCK,
                           amount=amount, currency=currency,
                           raw={"description": description, "reference": reference})


class RazorpayAdapter:
    """Razorpay Payment Links API. Keys (key_id/key_secret) from env, never inlined."""

    name = RAZORPAY

    def __init__(self, *, key_id: str, key_secret: str, http: Any = None) -> None:
        self._auth = (key_id, key_secret)
        self._http = http

    def _client(self):
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(base_url="https://api.razorpay.com/v1",
                                           auth=self._auth, timeout=30.0)
        return self._http

    async def create_link(self, *, amount, currency, description, reference, customer=None) -> PaymentLink:
        payload = {"amount": amount, "currency": currency, "description": description,
                   "reference_id": reference, "accept_partial": False}
        if customer:
            payload["customer"] = customer
        resp = await self._client().post("/payment_links", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return PaymentLink(url=data["short_url"], id=data["id"], provider=RAZORPAY,
                           amount=amount, currency=currency, raw=data)


class StripeAdapter:
    """Stripe Payment Links. Requires a pre-created price id passed as reference's price."""

    name = STRIPE

    def __init__(self, *, api_key: str, http: Any = None) -> None:
        self._api_key = api_key
        self._http = http

    def _client(self):
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(
                base_url="https://api.stripe.com/v1",
                headers={"Authorization": f"Bearer {self._api_key}"}, timeout=30.0)
        return self._http

    async def create_link(self, *, amount, currency, description, reference, customer=None) -> PaymentLink:
        # Stripe payment links bind to a price; for ad-hoc amounts callers pass a price id
        # in customer={"price": "price_..."}. We never see card data either way.
        price = (customer or {}).get("price")
        data = {"line_items[0][price]": price, "line_items[0][quantity]": "1"}
        resp = await self._client().post("/payment_links", data=data)
        resp.raise_for_status()
        body = resp.json()
        return PaymentLink(url=body["url"], id=body["id"], provider=STRIPE,
                           amount=amount, currency=currency, raw=body)


class PayUAdapter:
    """PayU hosted checkout link (simplified). Merchant key/salt from env."""

    name = PAYU

    def __init__(self, *, base_url: str, merchant_key: str, http: Any = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._merchant_key = merchant_key
        self._http = http

    def _client(self):
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(base_url=self._base_url, timeout=30.0)
        return self._http

    async def create_link(self, *, amount, currency, description, reference, customer=None) -> PaymentLink:
        payload = {"key": self._merchant_key, "amount": amount, "productinfo": description,
                   "txnid": reference, "currency": currency}
        resp = await self._client().post("/payment-links", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return PaymentLink(url=data["paymentLink"], id=data.get("id", reference), provider=PAYU,
                           amount=amount, currency=currency, raw=data)


def build_payment_provider(name: str, settings: Any) -> PaymentProvider:
    """Construct the named provider from settings (env). Unknown -> ValueError."""
    key = (name or MOCK).strip().lower()
    if key == MOCK:
        return MockPaymentProvider()
    if key == RAZORPAY:
        return RazorpayAdapter(key_id=settings.razorpay_key_id, key_secret=settings.razorpay_key_secret)
    if key == STRIPE:
        return StripeAdapter(api_key=settings.stripe_api_key)
    if key == PAYU:
        return PayUAdapter(base_url=settings.payu_base_url, merchant_key=settings.payu_merchant_key)
    raise ValueError(f"unknown payment provider {name!r}")
