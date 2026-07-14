"""Image / brochure reader behind a Protocol.

Real impl asks a multimodal model (Gemini, via its OpenAI-compatible endpoint) to
transcribe the image faithfully; it reuses the configured provider rather than
hardcoding Gemini. MOCK returns canned text for deterministic tests. Byte-capped.
"""

from __future__ import annotations

import base64
from typing import Any, Protocol, runtime_checkable

from app.ingestion.base import NormalizedDoc
from app.ingestion.website import OversizeError

MAX_IMAGE_BYTES = 8_000_000  # 8 MB

_TRANSCRIBE_PROMPT = (
    "You are an OCR + layout reader. Transcribe ALL text in this image faithfully — "
    "prices, hours, offers, contact details, addresses. Do not invent anything. "
    "Return plain text only."
)


@runtime_checkable
class ImageReader(Protocol):
    async def read(self, *, data: bytes, filename: str, media_type: str = "image/png") -> NormalizedDoc: ...


def _guard_size(data: bytes) -> None:
    if len(data) > MAX_IMAGE_BYTES:
        raise OversizeError(f"image {len(data)} bytes exceeds cap {MAX_IMAGE_BYTES}")


class MultimodalImageReader:
    """Calls the configured multimodal provider's OpenAI-compatible vision endpoint.

    ``http`` is an httpx-style async client (injected for tests). Defaults to the
    Gemini OpenAI-compat endpoint from settings.
    """

    def __init__(self, *, base_url: str, api_key: str, model: str, http: Any = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._http = http

    @classmethod
    def from_settings(cls, settings: Any, *, http: Any = None) -> "MultimodalImageReader":
        return cls(base_url=settings.gemini_base_url, api_key=settings.gemini_api_key,
                   model=settings.gemini_model, http=http)

    def _client(self):
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(
                base_url=self._base_url,
                headers={"Authorization": f"Bearer {self._api_key}"}, timeout=60.0,
            )
        return self._http

    async def read(self, *, data: bytes, filename: str, media_type: str = "image/png") -> NormalizedDoc:
        _guard_size(data)
        b64 = base64.b64encode(data).decode()
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": _TRANSCRIBE_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{b64}"}},
            ]}],
        }
        resp = await self._client().post("/chat/completions", json=payload)
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
        return NormalizedDoc(text=text, source=filename, source_uri=filename,
                             metadata={"kind": "image"})


class MockImageReader:
    """Deterministic test double (no model call)."""

    def __init__(self, text: str = "Brochure: Diwali offer 20% off, open 10am-9pm.") -> None:
        self._text = text

    async def read(self, *, data: bytes, filename: str, media_type: str = "image/png") -> NormalizedDoc:
        _guard_size(data)
        return NormalizedDoc(text=self._text, source=filename, source_uri=filename,
                             metadata={"kind": "image"})
