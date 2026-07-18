"""Provider-agnostic BSP (Business Solution Provider) interface.

This is the **transport boundary**: how message bytes get to and from WhatsApp,
and how we read the two health signals the anti-ban gate depends on (messaging
quality rating + 24h send tier). No consent, session-window, pacing, or quality
*decisions* live here — those belong to ``app/antiban``. A concrete provider only
speaks HTTP (or, for MOCK, speaks to memory).

All methods are async: the app and webhooks are async, and the real provider does
network I/O via httpx.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class QualityRating(str, Enum):
    """Meta/360dialog messaging quality rating for a phone number."""

    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def parse(cls, value: str | None) -> "QualityRating":
        try:
            return cls((value or "").upper())
        except ValueError:
            return cls.UNKNOWN


class MessagingTier(str, Enum):
    """Meta/360dialog ``messaging_limit_tier`` — unique users you may open a
    24h conversation with per rolling day."""

    TIER_250 = "TIER_250"
    TIER_1K = "TIER_1K"
    TIER_10K = "TIER_10K"
    TIER_100K = "TIER_100K"
    TIER_UNLIMITED = "TIER_UNLIMITED"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def parse(cls, value: str | None) -> "MessagingTier":
        try:
            return cls((value or "").upper())
        except ValueError:
            return cls.UNKNOWN


@dataclass(slots=True)
class SendResult:
    """Outcome of a send. ``message_id`` is the WhatsApp wamid used later to
    correlate delivery/read/failed status callbacks."""

    provider: str
    to: str
    message_id: str | None
    status: str
    raw: dict[str, Any] = field(default_factory=dict)


class BSP(abc.ABC):
    """Contract every provider implements."""

    provider_name: str = "base"

    @abc.abstractmethod
    async def send_template(
        self,
        *,
        to: str,
        template_name: str,
        language: str,
        components: list[dict[str, Any]] | None = None,
    ) -> SendResult:
        """Send a pre-approved template (the only thing allowed outside the 24h
        window). ``components`` is the Cloud-API components array (header/body
        params, buttons)."""

    @abc.abstractmethod
    async def send_freeform(
        self,
        *,
        to: str,
        text: str,
        preview_url: bool = False,
    ) -> SendResult:
        """Send a free-form text message (only valid inside the 24h window — the
        gate enforces that, not this layer)."""

    @abc.abstractmethod
    async def get_quality_rating(self) -> QualityRating:
        """Current messaging quality rating for the configured number."""

    @abc.abstractmethod
    async def get_messaging_tier(self) -> MessagingTier:
        """Current messaging limit tier for the configured number."""

    async def send_location(
        self,
        *,
        to: str,
        latitude: float,
        longitude: float,
        name: str | None = None,
        address: str | None = None,
    ) -> SendResult:
        """Send a native WhatsApp location message (only valid inside the 24h window —
        the gate enforces that). Default raises; concrete providers override."""
        raise NotImplementedError(f"{self.provider_name} does not implement send_location")

    async def send_media(
        self,
        *,
        to: str,
        media_type: str,
        link: str,
        caption: str | None = None,
        filename: str | None = None,
    ) -> SendResult:
        """Send a media message by hosted URL: ``media_type`` is one of
        'image' | 'document' | 'video' | 'audio' (posters -> image, PDFs ->
        document). ``filename`` names a document; ``caption`` is shown with
        image/video/document. Only valid inside the 24h window — the gate
        enforces that. Default raises; concrete providers override."""
        raise NotImplementedError(f"{self.provider_name} does not implement send_media")

    async def aclose(self) -> None:
        """Release transport resources (HTTP client, etc.). Default no-op."""
        return None
