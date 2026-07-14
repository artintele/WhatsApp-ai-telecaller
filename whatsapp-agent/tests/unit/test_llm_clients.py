"""Swappable LLM provider: Gemini / ChatGPT (OpenAI) / Groq / Sarvam, config-driven.

All four speak the OpenAI-compatible chat schema, so they share one transport. These
tests prove the factory selects the right provider + model from settings and that the
shared /chat/completions path parses a reply — using a fake httpx client (no network).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.rag.llm_clients import (
    GeminiClient,
    GroqClient,
    OpenAIClient,
    SarvamClient,
    build_chat_client,
    build_router,
    resolve_provider,
)


def _settings(provider="sarvam"):
    return SimpleNamespace(
        llm_provider=provider,
        sarvam_api_key="sk-sarvam", sarvam_base_url="https://api.sarvam.ai",
        sarvam_routine_model="sarvam-m", sarvam_complex_model="sarvam-105b",
        openai_api_key="sk-openai", openai_fallback_model="gpt-4o",
        openai_embedding_model="text-embedding-3-large",
        gemini_api_key="sk-gemini",
        gemini_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        gemini_model="gemini-2.5-flash",
        groq_api_key="sk-groq", groq_base_url="https://api.groq.com/openai/v1",
        groq_model="llama-3.3-70b-versatile",
    )


class _FakeResp:
    def __init__(self, content):
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


class _FakeHTTP:
    def __init__(self, content):
        self._content = content
        self.calls: list[tuple] = []

    async def post(self, path, json):
        self.calls.append((path, json))
        return _FakeResp(self._content)


# --- factory selection -------------------------------------------------------

def test_build_chat_client_selects_each_provider():
    s = _settings()
    assert isinstance(build_chat_client("gemini", s), GeminiClient)
    assert isinstance(build_chat_client("groq", s), GroqClient)
    assert isinstance(build_chat_client("openai", s), OpenAIClient)
    assert isinstance(build_chat_client("sarvam", s), SarvamClient)


def test_aliases_resolve():
    assert resolve_provider("chatgpt") == "openai"
    assert resolve_provider("GPT-4o") == "openai"
    assert resolve_provider("google") == "gemini"


def test_unknown_provider_rejected():
    with pytest.raises(ValueError):
        build_chat_client("mistral", _settings())


def test_provider_wires_base_url_key_and_model():
    g = build_chat_client("gemini", _settings())
    assert g.model == "gemini-2.5-flash"
    assert g._base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert g._api_key == "sk-gemini"


def test_build_router_uses_configured_provider():
    router = build_router(_settings(provider="groq"))
    assert isinstance(router._routine, GroqClient) and isinstance(router._complex, GroqClient)
    assert router._routine.model == "llama-3.3-70b-versatile"


# --- shared OpenAI-compatible chat path --------------------------------------

@pytest.mark.parametrize("provider,expected_model", [
    ("gemini", "gemini-2.5-flash"),
    ("groq", "llama-3.3-70b-versatile"),
    ("openai", "gpt-4o"),
])
async def test_complete_hits_chat_completions(provider, expected_model):
    client = build_chat_client(provider, _settings())
    client._client = _FakeHTTP("the AI reply")  # inject fake transport
    out = await client.complete(system="You are helpful.", user="hi")
    assert out == "the AI reply"
    path, payload = client._client.calls[0]
    assert path == "/chat/completions" and payload["model"] == expected_model
    assert payload["messages"][0]["role"] == "system"


async def test_complete_threads_history_into_messages():
    """Prior turns are sent between the system prompt and the current message (memory),
    and malformed turns are dropped."""
    client = build_chat_client("gemini", _settings())
    client._client = _FakeHTTP("ok")
    await client.complete(system="S", user="book it", history=[
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "Welcome! How can I help?"},
        {"role": "bad", "content": "x"},      # invalid role -> dropped
        {"role": "user", "content": ""},        # empty -> dropped
    ])
    _, payload = client._client.calls[0]
    msgs = payload["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[1]["content"] == "hi" and msgs[-1]["content"] == "book it"


async def test_router_generates_via_chosen_provider():
    router = build_router(_settings(provider="gemini"))
    router._routine._client = _FakeHTTP("gemini says hello")
    gen = await router.generate(system="s", user="hi", query="hi")
    assert gen.text == "gemini says hello" and gen.tier == "routine"
