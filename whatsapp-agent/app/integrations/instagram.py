"""Instagram reel import for the content library.

The legitimate way to pull a hospital's own reels is the **Instagram Graph API
Business Discovery** endpoint (the account must be an Instagram Business/Creator
account linked to a Facebook Page, with an access token) — NOT scraping the public
profile, which is unreliable and against Meta's terms. This module is a small
Protocol with two implementations:

  * ``MockInstagramSource`` — returns sample hospital reels so the content library
    and nurture playbooks work end-to-end with no credentials.
  * ``GraphInstagramSource`` — calls Business Discovery when a handle + token are
    configured (settings), returning real reels.

Both yield normalized dicts ready to become ``ContentAsset`` rows.

Phase: content library.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class InstagramSource(Protocol):
    async def fetch_reels(self, handle: str, *, limit: int = 12) -> list[dict]: ...


def _asset(external_id: str, *, title: str, url: str, thumb: str | None,
           caption: str | None, tags: list[str] | None = None) -> dict:
    return {"kind": "reel", "title": title, "url": url, "thumbnail_url": thumb,
            "caption": caption, "source": "instagram", "external_id": external_id,
            "tags": tags or []}


class MockInstagramSource:
    """Sample reels for the demo — mirrors what Business Discovery would return."""

    async def fetch_reels(self, handle: str, *, limit: int = 12) -> list[dict]:
        h = handle.lstrip("@") or "examplehospital"
        base = f"https://www.instagram.com/{h}/reel"
        samples = [
            _asset("IG-REEL-1", title="Knee replacement — what to expect",
                   url=f"{base}/knee-replacement/", thumb=None,
                   caption="Dr. Rao walks through a modern knee replacement, step by step.",
                   tags=["knee_replacement", "orthopedics"]),
            _asset("IG-REEL-2", title="Patient story: back on her feet in 3 weeks",
                   url=f"{base}/knee-testimonial/", thumb=None,
                   caption="A real patient shares her recovery after knee surgery .",
                   tags=["knee_replacement", "testimonial"]),
            _asset("IG-REEL-3", title="Heart health: when to see a cardiologist",
                   url=f"{base}/cardiology-signs/", thumb=None,
                   caption="Five signs it's time for a heart check-up.",
                   tags=["cardiology"]),
            _asset("IG-REEL-4", title="Cataract surgery in 15 minutes",
                   url=f"{base}/cataract/", thumb=None,
                   caption="Bladeless cataract surgery, explained simply.",
                   tags=["cataract", "ophthalmology"]),
        ]
        return samples[:limit]


class GraphInstagramSource:
    """Instagram Graph API Business Discovery: real reels for a connected account.

    Requires the hospital's IG Business account linked to a Facebook Page and a
    page/user access token with ``instagram_basic`` + ``pages_show_list``.
    """

    def __init__(self, *, access_token: str, ig_user_id: str,
                 graph_version: str = "v20.0", client: Any | None = None) -> None:
        self._token = access_token
        self._ig_user_id = ig_user_id
        self._version = graph_version
        self._client = client

    async def fetch_reels(self, handle: str, *, limit: int = 12) -> list[dict]:
        import httpx

        client = self._client or httpx.AsyncClient(
            base_url="https://graph.facebook.com", timeout=30.0)
        # Business Discovery: query another business account by username via your own IG user.
        media_fields = "media{id,media_type,media_product_type,permalink,thumbnail_url,caption}"
        resp = await client.get(
            f"/{self._version}/{self._ig_user_id}",
            params={"access_token": self._token,
                    "fields": f"business_discovery.username({handle.lstrip('@')}){{{media_fields}}}"},
        )
        resp.raise_for_status()
        data = resp.json()
        media = (((data.get("business_discovery") or {}).get("media") or {}).get("data")) or []
        out: list[dict] = []
        for m in media:
            if m.get("media_product_type") not in ("REELS", "VIDEO", None):
                continue
            cap = m.get("caption")
            out.append(_asset(
                m.get("id"), title=(cap or "Reel")[:80],
                url=m.get("permalink") or "", thumb=m.get("thumbnail_url"),
                caption=cap))
            if len(out) >= limit:
                break
        return out


def build_instagram_source(settings: Any) -> InstagramSource:
    """Graph source when a token + IG user id are configured, else the mock."""
    token = getattr(settings, "instagram_access_token", "") or ""
    ig_user = getattr(settings, "instagram_ig_user_id", "") or ""
    if token and ig_user:
        return GraphInstagramSource(access_token=token, ig_user_id=ig_user,
                                    graph_version=getattr(settings, "meta_graph_version", "v20.0"))
    return MockInstagramSource()
