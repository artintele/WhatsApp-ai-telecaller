"""Meta WhatsApp Cloud API (direct) BSP adapter + factory selection (no network)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.bsp.base import MessagingTier, QualityRating
from app.bsp.factory import get_bsp
from app.bsp.providers.meta_cloud import MetaCloudBSP
from app.bsp.providers.mock import MockBSP


def _settings(provider="meta_cloud"):
    return SimpleNamespace(
        bsp_provider=provider, whatsapp_access_token="EAAG-token",
        whatsapp_phone_number_id="PNID123", meta_graph_version="v20.0",
        threesixty_api_key="", threesixty_base_url="https://waba-v2.360dialog.io",
    )


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeHTTP:
    def __init__(self, payload):
        self._payload = payload
        self.posts: list[tuple] = []
        self.gets: list[tuple] = []

    async def post(self, path, json):
        self.posts.append((path, json))
        return _FakeResp(self._payload)

    async def get(self, path, params=None):
        self.gets.append((path, params))
        return _FakeResp(self._payload)


# --- factory selection -------------------------------------------------------

def test_factory_selects_meta_cloud_and_aliases():
    assert isinstance(get_bsp(_settings("meta_cloud")), MetaCloudBSP)
    assert isinstance(get_bsp(_settings("meta")), MetaCloudBSP)
    assert isinstance(get_bsp(_settings("mock")), MockBSP)


def test_base_url_uses_graph_version_and_phone_id_in_path():
    bsp = MetaCloudBSP(settings=_settings())
    assert bsp._base_url == "https://graph.facebook.com/v20.0"
    assert bsp._messages_path() == "/PNID123/messages"


# --- send paths --------------------------------------------------------------

@pytest.mark.asyncio
async def test_send_freeform_posts_meta_payload_and_parses_wamid():
    http = _FakeHTTP({"messages": [{"id": "wamid.ABC"}]})
    bsp = MetaCloudBSP(settings=_settings(), client=http)
    res = await bsp.send_freeform(to="919812345670", text="Hi from RNS")
    assert res.message_id == "wamid.ABC" and res.provider == "meta_cloud" and res.status == "sent"
    path, body = http.posts[0]
    assert path == "/PNID123/messages"
    assert body["messaging_product"] == "whatsapp" and body["type"] == "text"
    assert body["to"] == "919812345670" and body["text"]["body"] == "Hi from RNS"


@pytest.mark.asyncio
async def test_send_template_payload():
    http = _FakeHTTP({"messages": [{"id": "wamid.T"}]})
    bsp = MetaCloudBSP(settings=_settings(), client=http)
    res = await bsp.send_template(to="919812345670", template_name="greeting", language="en")
    assert res.message_id == "wamid.T"
    _, body = http.posts[0]
    assert body["type"] == "template" and body["template"]["name"] == "greeting"


@pytest.mark.asyncio
async def test_quality_and_tier_read_from_number_node():
    http = _FakeHTTP({"quality_rating": "GREEN", "messaging_limit_tier": "TIER_1K"})
    bsp = MetaCloudBSP(settings=_settings(), client=http)
    assert await bsp.get_quality_rating() == QualityRating.GREEN
    assert await bsp.get_messaging_tier() == MessagingTier.TIER_1K
    assert http.gets[0][0] == "/PNID123"
