"""Meta WhatsApp Cloud API provider (direct, no BSP middleman).

Talks straight to Meta's Graph API — the same ``/messages`` schema 360dialog mirrors,
but the phone-number-id is in the path and auth is a Bearer access token. Works with
Meta's free **test number** (instant, no business verification) and with a real
number once connected. Transport only; all consent/window/pacing/quality decisions
stay in ``app/antiban``.

Endpoints
---------
POST {base}/{phone_number_id}/messages   — send template / text / location
GET  {base}/{phone_number_id}?fields=quality_rating,messaging_limit_tier
     — the two anti-ban health signals for this number.

Credentials are read from settings (env), never hard-coded.
"""

from __future__ import annotations

from typing import Any

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.bsp.base import BSP, MessagingTier, QualityRating, SendResult


def _is_retryable(exc: BaseException) -> bool:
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


class MetaCloudBSP(BSP):
    provider_name = "meta_cloud"

    def __init__(
        self,
        *,
        access_token: str | None = None,
        phone_number_id: str | None = None,
        graph_version: str | None = None,
        base_url: str | None = None,
        settings: Any | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if settings is None and (access_token is None or phone_number_id is None):
            from app.core.config import get_settings

            settings = get_settings()
        if settings is not None:
            access_token = access_token or settings.whatsapp_access_token
            phone_number_id = phone_number_id or settings.whatsapp_phone_number_id
            graph_version = graph_version or settings.meta_graph_version

        self._token = access_token or ""
        self._phone_number_id = phone_number_id or ""
        self._base_url = (base_url or f"https://graph.facebook.com/{graph_version or 'v20.0'}").rstrip("/")
        self._client = client

    # --- transport plumbing -------------------------------------------------

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers={"Authorization": f"Bearer {self._token}"},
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
        return messages[0].get("id") if isinstance(messages, list) and messages else None

    def _messages_path(self) -> str:
        return f"/{self._phone_number_id}/messages"

    async def _number_record(self) -> dict[str, Any]:
        return await self._get(
            f"/{self._phone_number_id}",
            params={"fields": "quality_rating,messaging_limit_tier"},
        )

    # --- BSP contract -------------------------------------------------------

    async def send_template(self, *, to: str, template_name: str, language: str,
                            components: list[dict[str, Any]] | None = None) -> SendResult:
        template: dict[str, Any] = {"name": template_name, "language": {"code": language}}
        if components:
            template["components"] = components
        data = await self._post(self._messages_path(), {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": to, "type": "template", "template": template,
        })
        return SendResult(provider=self.provider_name, to=to,
                          message_id=self._first_wamid(data), status="sent", raw=data)

    async def send_freeform(self, *, to: str, text: str, preview_url: bool = False) -> SendResult:
        data = await self._post(self._messages_path(), {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": to, "type": "text", "text": {"body": text, "preview_url": preview_url},
        })
        return SendResult(provider=self.provider_name, to=to,
                          message_id=self._first_wamid(data), status="sent", raw=data)

    async def send_location(self, *, to: str, latitude: float, longitude: float,
                            name: str | None = None, address: str | None = None) -> SendResult:
        location: dict[str, Any] = {"latitude": latitude, "longitude": longitude}
        if name:
            location["name"] = name
        if address:
            location["address"] = address
        data = await self._post(self._messages_path(), {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": to, "type": "location", "location": location,
        })
        return SendResult(provider=self.provider_name, to=to,
                          message_id=self._first_wamid(data), status="sent", raw=data)

    async def send_media(self, *, to: str, media_type: str, link: str,
                         caption: str | None = None, filename: str | None = None) -> SendResult:
        media: dict[str, Any] = {"link": link}
        if caption and media_type in ("image", "video", "document"):
            media["caption"] = caption
        if filename and media_type == "document":
            media["filename"] = filename
        data = await self._post(self._messages_path(), {
            "messaging_product": "whatsapp", "recipient_type": "individual",
            "to": to, "type": media_type, media_type: media,
        })
        return SendResult(provider=self.provider_name, to=to,
                          message_id=self._first_wamid(data), status="sent", raw=data)

    async def get_quality_rating(self) -> QualityRating:
        rec = await self._number_record()
        return QualityRating.parse(rec.get("quality_rating"))

    async def get_messaging_tier(self) -> MessagingTier:
        rec = await self._number_record()
        return MessagingTier.parse(rec.get("messaging_limit_tier"))

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
