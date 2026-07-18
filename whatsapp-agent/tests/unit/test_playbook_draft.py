"""Phase C: AI-drafting a playbook from a plain-English brief (MOCK-LLM path)."""

from __future__ import annotations

import asyncio

from app.api.mock_data import MockOperatorRepository
from app.playbooks.draft import draft_playbook, resolve_content_tags
from app.playbooks.engine import EVENT_KEYS, ROLE_KEYS


class _NoKeySettings:
    llm_provider = "mock"
    sarvam_api_key = openai_api_key = gemini_api_key = groq_api_key = ""


def test_mock_draft_is_template_first_and_valid():
    repo = MockOperatorRepository()
    tags = sorted({t for a in repo.list_content() for t in a["tags"]})
    d = asyncio.run(draft_playbook(
        "When someone enquires about knee surgery from our Instagram ad, welcome them, "
        "share a reel and brochure, then invite them for a consultation.",
        event=None, content_tags=tags, settings=_NoKeySettings()))

    assert d["trigger_event"] in EVENT_KEYS
    assert d["trigger_event"] == "ad_enquiry"  # inferred from the brief
    assert d["tracks"] and all(t["role"] in ROLE_KEYS for t in d["tracks"])
    # First step is a template -> compliant outside the 24h window.
    assert d["tracks"][0]["steps"][0]["template_name"]

    # Content auto-pick resolves a knee asset from the library by tag.
    resolve_content_tags(d, lambda **kw: repo.list_content(**kw))
    media = [s.get("media") for t in d["tracks"] for s in t["steps"] if s.get("media")]
    assert media and "knee" in (media[0]["url"] + media[0]["title"]).lower()


def test_event_override_is_respected():
    d = asyncio.run(draft_playbook("remind them", event="payment_due",
                                   content_tags=[], settings=_NoKeySettings()))
    assert d["trigger_event"] == "payment_due"
