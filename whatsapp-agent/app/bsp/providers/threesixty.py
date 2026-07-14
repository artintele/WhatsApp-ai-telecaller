"""360dialog WhatsApp Cloud API provider (waba-v2).

Transport only. 360dialog's Cloud API mirrors Meta's Graph ``/messages`` schema.
Auth is the ``D360-API-KEY`` header; that key is bound to a single WhatsApp phone
number on 360dialog's side, so no phone-number-id appears in the message path.

Endpoints used
--------------
POST {base}/messages
    Send template + free-form messages. Body is the standard Meta Cloud API
    payload: ``{"messaging_product": "whatsapp", "to": ..., "type": ...}``.
    Response: ``{"messages": [{"id": "<wamid>"}], ...}``.

GET {base}/phone_numbers
    Supplies BOTH anti-ban signals, per phone number (mirrors Meta's
    ``GET /{WABA_ID}/phone_numbers``):
      * ``quality_rating``       -> GREEN | YELLOW | RED   (messaging quality)
      * ``messaging_limit_tier`` -> TIER_1K | TIER_10K ... (24h send tier)
    360dialog ALSO pushes the same data via the ``phone_number_quality_update``
    webhook event — that push is the primary path the gate watches; this GET is
    the poll fallback (cadence = settings.quality_poll_interval_seconds).

Credentials are read from settings (env), never hard-coded.
"""

from __future__ import annotations

from typing import Any

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.bsp.base import BSP, MessagingTier, QualityRating, SendResult

_AUTH_HEADER = "D360-API-KEY"


def _is_retryable(exc: BaseException) -> bool:
    """Retry only transient failures: network errors, 429, and 5xx."""
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return False


_retry_transient = retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=8),
    retry=retry_if_exception(_is_retryable),
)


class ThreeSixtyDialogBSP(BSP):
    provider_name = "360dialog"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        phone_number_id: str | None = None,
        settings: Any | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        # Pull from settings (env) unless caller injected explicit values/client.
        if settings is None and (api_key is None or base_url is None):
            from app.core.config import get_settings

            settings = get_settings()
        if settings is not None:
            api_key = api_key or settings.threesixty_api_key
            base_url = base_url or settings.threesixty_base_url
            phone_number_id = phone_number_id or settings.whatsapp_phone_number_id

        self._api_key = api_key or ""
        self._base_url = (base_url or "").rstrip("/")
        self._phone_number_id = phone_number_id or ""
        self._client = client

    # --- transport plumbing -------------------------------------------------

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers={_AUTH_HEADER: self._api_key},
                timeout=30.0,
            )
        return self._client

    @_retry_transient
    async def _post(self, path: str, json: dict[str, Any]) -> dict[str, Any]:
        resp = await self._get_client().post(path, json=json)
        resp.raise_for_status()
        return resp.json()

    @_retry_transient
    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self._get_client().get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _first_wamid(data: dict[str, Any]) -> str | None:
        messages = data.get("messages") or []
        if messages and isinstance(messages, list):
            return messages[0].get("id")
        return None

    async def _phone_number_record(self) -> dict[str, Any]:
        """Fetch the configured number's record from GET /phone_numbers.

        Response may be Meta-style ``{"data": [...]}`` or a bare list/object;
        handle all three and match the configured phone_number_id when present.
        """
        data = await self._get(
            "/phone_numbers",
            params={"fields": "quality_rating,messaging_limit_tier"},
        )
        records = data.get("data") if isinstance(data, dict) else data
        if isinstance(records, dict):
            records = [records]
        if not records:
            return {}
        if self._phone_number_id:
            for rec in records:
                if rec.get("id") == self._phone_number_id:
                    return rec
        return records[0]

    # --- BSP contract -------------------------------------------------------

    async def send_template(
        self,
        *,
        to: str,
        template_name: str,
        language: str,
        components: list[dict[str, Any]] | None = None,
    ) -> SendResult:
        template: dict[str, Any] = {"name": template_name, "language": {"code": language}}
        if components:
            template["components"] = components
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": template,
        }
        data = await self._post("/messages", payload)
        return SendResult(
            provider=self.provider_name,
            to=to,
            message_id=self._first_wamid(data),
            status="sent",
            raw=data,
        )

    async def send_freeform(self, *, to: str, text: str, preview_url: bool = False) -> SendResult:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"body": text, "preview_url": preview_url},
        }
        data = await self._post("/messages", payload)
        return SendResult(
            provider=self.provider_name,
            to=to,
            message_id=self._first_wamid(data),
            status="sent",
            raw=data,
        )

    async def send_location(self, *, to: str, latitude: float, longitude: float,
                            name: str | None = None, address: str | None = None) -> SendResult:
        location: dict[str, Any] = {"latitude": latitude, "longitude": longitude}
        if name:
            location["name"] = name
        if address:
            location["address"] = address
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "location",
            "location": location,
        }
        data = await self._post("/messages", payload)
        return SendResult(provider=self.provider_name, to=to,
                          message_id=self._first_wamid(data), status="sent", raw=data)

    async def get_quality_rating(self) -> QualityRating:
        rec = await self._phone_number_record()
        return QualityRating.parse(rec.get("quality_rating"))

    async def get_messaging_tier(self) -> MessagingTier:
        rec = await self._phone_number_record()
        return MessagingTier.parse(rec.get("messaging_limit_tier"))

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
