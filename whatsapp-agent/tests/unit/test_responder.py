"""Real LLM brain wiring: embedder selection, grounded sales responder, playground.

All offline — a fake LLM client captures the prompt, and real clients are only
constructed (never called over the network).
"""

from __future__ import annotations

import pytest

from app.agent.playground import PlaygroundService
from app.agent.responder import SalesResponder, build_sales_responder
from app.api.mock_knowledge import build_mock_knowledge
from app.core.config import Settings
from app.rag.fetch import Chunk
from app.rag.llm_clients import OpenAICompatEmbedder, build_embedder, has_llm_key


def _settings(**over) -> Settings:
    base = dict(database_url="postgresql+psycopg://u:p@localhost/wa", redis_url="redis://x:6379/0")
    base.update(over)
    return Settings(**base)  # type: ignore[arg-type]


class FakeLLM:
    """Records the last system/user prompt; returns a canned reply (no network)."""

    model = "fake"

    def __init__(self, reply: str = "Sure! Our fee is ₹5,000 — want me to send a demo link?") -> None:
        self.reply = reply
        self.system = self.user = None
        self.history = None

    async def complete(self, *, system: str, user: str, temperature: float = 0.3,
                       history: list[dict] | None = None) -> str:
        self.system, self.user, self.history = system, user, history
        return self.reply


# --- embedder selection ------------------------------------------------------

def test_no_key_means_no_real_embedder():
    assert build_embedder(_settings(llm_provider="gemini")) is None
    assert has_llm_key(_settings(llm_provider="gemini")) is False


def test_unknown_or_mock_provider_is_graceful():
    # `mock`/unknown sentinel must not raise — it means "use the MOCK path".
    assert build_embedder(_settings(llm_provider="mock")) is None
    assert has_llm_key(_settings(llm_provider="mock")) is False


def test_gemini_key_selects_real_embedder():
    s = _settings(llm_provider="gemini", gemini_api_key="test-key")
    emb = build_embedder(s)
    assert isinstance(emb, OpenAICompatEmbedder)
    assert emb.model == s.gemini_embedding_model
    assert has_llm_key(s) is True


def test_groq_falls_back_to_openai_embeddings_when_available():
    assert build_embedder(_settings(llm_provider="groq")) is None  # no embeddings, no openai key
    emb = build_embedder(_settings(llm_provider="groq", groq_api_key="g", openai_api_key="o"))
    assert isinstance(emb, OpenAICompatEmbedder)


# --- grounded sales responder ------------------------------------------------

PROFILES = lambda: {  # noqa: E731
    "org-demo": {"name": "Artintele Academy", "details": "We sell an AI course.",
                 "policies": "7-day refund."}
}


@pytest.mark.asyncio
async def test_responder_grounds_prompt_on_profile_and_chunks():
    fake = FakeLLM()
    responder = SalesResponder(client=fake, profiles=PROFILES)
    chunks = [Chunk(content="The course fee is ₹5,000.", score=0.9, org_id="org-demo",
                    title="Fee", source="faq.md", source_uri=None, chunk_index=0, language="en")]

    reply = await responder("what's the fee?", chunks, "org-demo")

    assert reply == fake.reply
    assert fake.user == "what's the fee?"
    # The KB chunk, the profile, and the persona rules are all in the system prompt.
    assert "₹5,000" in fake.system
    assert "Artintele Academy" in fake.system and "7-day refund" in fake.system
    assert "ONLY from the CONTEXT" in fake.system and "customer's language" in fake.system


@pytest.mark.asyncio
async def test_responder_includes_qualification_questions():
    fake = FakeLLM()
    profiles = lambda: {"org-demo": {"name": "Acme",  # noqa: E731
                                     "qualification_questions": ["What's your budget?",
                                                                 "How big is your team?"]}}
    responder = SalesResponder(client=fake, profiles=profiles)
    await responder("hi", [], "org-demo")
    assert "qualification questions" in fake.system
    assert "What's your budget?" in fake.system and "How big is your team?" in fake.system


@pytest.mark.asyncio
async def test_responder_omits_qualify_rule_when_none():
    fake = FakeLLM()
    responder = SalesResponder(client=fake, profiles=lambda: {"org-demo": {"name": "Acme"}})
    await responder("hi", [], "org-demo")
    assert "qualification questions" not in fake.system


@pytest.mark.asyncio
async def test_responder_greets_only_on_first_turn_and_passes_history():
    fake = FakeLLM()
    profiles = lambda: {"org-demo": {"name": "Apollo", "role_mode": "receptionist",  # noqa: E731
                                     "opener": "Welcome to {business_name}! How can I help?"}}
    responder = SalesResponder(client=fake, profiles=profiles)

    # First turn (no history): greeting instruction present.
    await responder("hello", [], "org-demo")
    assert "FIRST message" in fake.system and "Welcome to Apollo" in fake.system

    # Later turn (history present): no greeting instruction, and history is forwarded
    # to the model so it remembers the conversation.
    history = [{"role": "user", "content": "hello"},
               {"role": "assistant", "content": "Welcome to Apollo! How can I help?"}]
    await responder("my name is Shashank", [], "org-demo", history=history)
    assert "FIRST message" not in fake.system
    assert fake.history == history
    # The memory + hard-grounding rules are always present.
    assert "AT MOST" in fake.system and "ONLY from the CONTEXT" in fake.system


@pytest.mark.asyncio
async def test_receptionist_prompt_has_booking_flow_and_safety():
    fake = FakeLLM()
    responder = SalesResponder(
        client=fake, profiles=lambda: {"org-demo": {"name": "Apollo", "role_mode": "receptionist"}})
    await responder("need an appointment", [], "org-demo")
    assert "Booking flow" in fake.system and "ER now" in fake.system


@pytest.mark.asyncio
async def test_responder_handles_empty_context():
    fake = FakeLLM(reply="I'm not sure — let me connect you with a teammate.")
    responder = SalesResponder(client=fake, profiles=dict)  # no profile
    await responder("do you offer X?", [], "org-demo")
    assert "no business information has been added yet" in fake.system


def test_build_sales_responder_requires_key():
    assert build_sales_responder(_settings(llm_provider="gemini"), PROFILES) is None
    r = build_sales_responder(_settings(llm_provider="gemini", gemini_api_key="k"), PROFILES)
    assert isinstance(r, SalesResponder)


# --- playground passes org_id to the responder -------------------------------

@pytest.mark.asyncio
async def test_playground_uses_responder_with_org_id():
    seen = {}

    async def responder(query, chunks, org_id, *, history=None, **kw):
        seen["org_id"] = org_id
        seen["n_chunks"] = len(chunks)
        return "human-sounding grounded reply"

    embedder, store = build_mock_knowledge()
    pg = PlaygroundService(embedder=embedder, store=store, responder=responder)
    res = await pg.chat(org_id="org-demo", text="course fee")

    assert res.reply == "human-sounding grounded reply"
    assert res.sent is False and res.grounded is True
    assert seen["org_id"] == "org-demo" and seen["n_chunks"] >= 1


@pytest.mark.asyncio
async def test_playground_without_responder_is_deterministic_mock():
    embedder, store = build_mock_knowledge()
    pg = PlaygroundService(embedder=embedder, store=store)  # no responder -> MOCK
    res = await pg.chat(org_id="org-demo", text="course fee")
    assert res.reply.startswith("Based on our information:")
