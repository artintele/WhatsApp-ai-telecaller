"""Select a BSP implementation from ``settings.bsp_provider``.

Providers are imported lazily so that, e.g., choosing MOCK never pulls in httpx
or the 360dialog client, and importing this module never triggers settings load.
"""

from __future__ import annotations

from typing import Any

from app.bsp.base import BSP

_THREESIXTY_ALIASES = {"360dialog", "threesixty", "three_sixty"}
_META_CLOUD_ALIASES = {"meta_cloud", "meta", "cloud", "whatsapp_cloud"}


def get_bsp(settings: Any | None = None) -> BSP:
    """Build the BSP for the configured provider.

    ``settings`` defaults to the app settings (read from env); any object exposing
    ``bsp_provider`` (and, for 360dialog, the threesixty_* fields) also works.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()

    provider = (getattr(settings, "bsp_provider", "") or "").strip().lower()

    if provider in _THREESIXTY_ALIASES:
        from app.bsp.providers.threesixty import ThreeSixtyDialogBSP

        return ThreeSixtyDialogBSP(settings=settings)

    if provider in _META_CLOUD_ALIASES:
        from app.bsp.providers.meta_cloud import MetaCloudBSP

        return MetaCloudBSP(settings=settings)

    if provider == "mock":
        from app.bsp.providers.mock import MockBSP

        return MockBSP()

    raise ValueError(f"Unknown BSP provider: {getattr(settings, 'bsp_provider', None)!r}")
