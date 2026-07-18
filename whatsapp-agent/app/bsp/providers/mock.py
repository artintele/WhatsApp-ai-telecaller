"""In-memory MOCK BSP for local dev and tests.

Simulates send/receive and quality signals with no network and no credentials.
Deterministic: message ids come from a counter (not random), quality rating and
tier are settable. Sent messages are logged to ``self.sent``; ``simulate_inbound``
appends a Meta-shaped webhook payload to ``self.inbox`` so the rest of the
pipeline can be exercised end-to-end without WhatsApp.

The simulate_* helpers are NOT part of the BSP contract — they are test affordances.
"""

from __future__ import annotations

from typing import Any

from app.bsp.base import BSP, MessagingTier, QualityRating, SendResult


class MockBSP(BSP):
    provider_name = "mock"

    def __init__(
        self,
        *,
        quality_rating: QualityRating = QualityRating.GREEN,
        messaging_tier: MessagingTier = MessagingTier.TIER_1K,
    ) -> None:
        self.quality_rating = quality_rating
        self.messaging_tier = messaging_tier
        self.sent: list[dict[str, Any]] = []
        self.inbox: list[dict[str, Any]] = []
        self._counter = 0

    def _next_id(self) -> str:
        self._counter += 1
        return f"wamid.MOCK{self._counter:06d}"

    # --- BSP contract -------------------------------------------------------

    async def send_template(
        self,
        *,
        to: str,
        template_name: str,
        language: str,
        components: list[dict[str, Any]] | None = None,
    ) -> SendResult:
        wamid = self._next_id()
        record = {
            "id": wamid,
            "to": to,
            "type": "template",
            "template": {"name": template_name, "language": language, "components": components or []},
        }
        self.sent.append(record)
        return SendResult(provider=self.provider_name, to=to, message_id=wamid, status="sent", raw=record)

    async def send_freeform(self, *, to: str, text: str, preview_url: bool = False) -> SendResult:
        wamid = self._next_id()
        record = {"id": wamid, "to": to, "type": "text", "text": text}
        self.sent.append(record)
        return SendResult(provider=self.provider_name, to=to, message_id=wamid, status="sent", raw=record)

    async def send_location(self, *, to: str, latitude: float, longitude: float,
                            name: str | None = None, address: str | None = None) -> SendResult:
        wamid = self._next_id()
        record = {"id": wamid, "to": to, "type": "location",
                  "location": {"latitude": latitude, "longitude": longitude,
                               "name": name, "address": address}}
        self.sent.append(record)
        return SendResult(provider=self.provider_name, to=to, message_id=wamid, status="sent", raw=record)

    async def send_media(self, *, to: str, media_type: str, link: str,
                         caption: str | None = None, filename: str | None = None) -> SendResult:
        wamid = self._next_id()
        record = {"id": wamid, "to": to, "type": media_type,
                  media_type: {"link": link, "caption": caption, "filename": filename}}
        self.sent.append(record)
        return SendResult(provider=self.provider_name, to=to, message_id=wamid, status="sent", raw=record)

    async def get_quality_rating(self) -> QualityRating:
        return self.quality_rating

    async def get_messaging_tier(self) -> MessagingTier:
        return self.messaging_tier

    # --- test / simulation affordances (not part of the BSP contract) -------

    def simulate_inbound(self, *, from_: str, text: str) -> dict[str, Any]:
        """Build and record a Meta-shaped inbound message webhook payload."""
        wamid = self._next_id()
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "contacts": [{"wa_id": from_}],
                                "messages": [
                                    {
                                        "from": from_,
                                        "id": wamid,
                                        "type": "text",
                                        "text": {"body": text},
                                    }
                                ],
                            },
                        }
                    ]
                }
            ],
        }
        self.inbox.append(payload)
        return payload

    def set_quality_rating(self, rating: QualityRating) -> None:
        self.quality_rating = rating
