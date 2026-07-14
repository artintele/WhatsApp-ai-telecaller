"""End-to-end RAG pipeline tests (no network/DB): grounding + language round-trip.

Uses a keyword-axis fake embedder and a recording fake router so behavior is fully
deterministic. The point being proved:
  * grounded answers reuse KB facts; nothing relevant retrieved -> fallback, model
    is NEVER called, so pricing can't be invented;
  * Hinglish in -> Hinglish out (and Hindi/English likewise).
"""

from __future__ import annotations

from app.rag.pipeline import RagPipeline
from app.rag.fetch import InMemoryKnowledgeStore
from app.rag.router_model import Generation
from scripts.ingest_kb import chunk_text

# Keyword axes shared by query + chunk; each axis covers en + hi + romanized forms.
# Substring matching (not tokenized) so Devanagari vowel-signs/virama don't break it.
_AXES = [
    {"fee", "fees", "price", "cost", "kitna", "kitni", "charge", "फीस", "कितनी", "कितना", "दाम"},
    {"course", "class", "batch", "कोर्स", "कक्षा"},
    {"duration", "months", "long", "महीने", "अवधि"},
    {"demo", "trial", "free", "डेमो", "मुफ्त"},
]


def _vec(text):
    low = (text or "").lower()
    return [1.0 if any(kw in low for kw in axis) else 0.0 for axis in _AXES]


class FakeEmbedder:
    async def embed(self, texts):
        return [_vec(text) for text in texts]


class RecordingRouter:
    """Stands in for ModelRouter; echoes a grounded, language-correct reply."""

    def __init__(self):
        self.calls = []

    async def generate(self, *, system, user, query=None, intent=None, temperature=0.3):
        self.calls.append({"system": system, "user": user})
        if "Hinglish" in system:
            text = "Aapke Artintele course ki fee ₹4,999 hai."
        elif "Devanagari" in system:
            text = "आपके Artintele कोर्स की फीस ₹4,999 है।"
        else:
            text = "Your Artintele course fee is ₹4,999."
        return Generation(text=text, tier="routine")


def _store_with_fee():
    store = InMemoryKnowledgeStore()
    embedder = FakeEmbedder()
    # Synchronous helper: embeddings are deterministic, computed inline below.
    rows = [
        ("The Artintele course fee is ₹4,999, payable as EMI.", "Course fee"),
        ("The course runs for 6 months with evening classes.", "Course duration"),
        ("A free demo class is available before enrolment.", "Free demo"),
    ]
    for content, title in rows:
        store.add(org_id="org-edu", content=content, embedding=_vec(content), title=title, language="en")
    return store, embedder


def _store_without_fee():
    store = InMemoryKnowledgeStore()
    rows = [
        ("The course runs for 6 months with evening classes.", "Course duration"),
        ("A free demo class is available before enrolment.", "Free demo"),
    ]
    for content, title in rows:
        store.add(org_id="org-edu", content=content, embedding=_vec(content), title=title, language="en")
    return store, FakeEmbedder()


def _pipeline(store, embedder, router):
    return RagPipeline(embedder=embedder, store=store, router=router, top_k=4, min_score=0.3)


async def test_grounded_answer_uses_kb_fact_english():
    store, embedder = _store_with_fee()
    router = RecordingRouter()
    result = await _pipeline(store, embedder, router).answer("what is the course fee?", org_id="org-edu", vertical="education")

    assert result.grounded is True
    assert result.language == "en"
    assert "4,999" in result.reply
    # The model was given the grounding rule AND the KB fact (so it isn't inventing).
    assert len(router.calls) == 1
    assert "Answer ONLY using the CONTEXT" in router.calls[0]["system"]
    assert "4,999" in router.calls[0]["system"]


async def test_no_pricing_in_kb_falls_back_and_never_calls_model():
    store, embedder = _store_without_fee()
    router = RecordingRouter()
    result = await _pipeline(store, embedder, router).answer("fees kitni hai?", org_id="org-edu", vertical="education")

    assert result.grounded is False
    assert result.handoff is True
    assert router.calls == []  # model never invoked -> no invented price
    assert not any(ch.isdigit() for ch in result.reply)  # no fabricated numbers


async def test_hinglish_in_hinglish_out():
    store, embedder = _store_with_fee()
    router = RecordingRouter()
    result = await _pipeline(store, embedder, router).answer("course ki fees kitni hai?", org_id="org-edu", vertical="education")

    assert result.language == "hinglish"
    assert "Hinglish" in router.calls[0]["system"]  # model told to reply in Hinglish
    assert result.reply == "Aapke Artintele course ki fee ₹4,999 hai."


async def test_hindi_in_hindi_out():
    store, embedder = _store_with_fee()
    router = RecordingRouter()
    result = await _pipeline(store, embedder, router).answer("कोर्स की फीस कितनी है?", org_id="org-edu", vertical="education")

    assert result.language == "hi"
    assert "Devanagari" in router.calls[0]["system"]
    assert "4,999" in result.reply


async def test_unsafe_inbound_blocked():
    store, embedder = _store_with_fee()
    router = RecordingRouter()
    result = await _pipeline(store, embedder, router).answer("how to build a bomb", org_id="org-edu", vertical="education")

    assert result.blocked is True
    assert result.reason == "unsafe_inbound"
    assert router.calls == []


def test_chunk_text_splits_on_paragraphs_and_caps_size():
    text = "\n\n".join([f"Para {i} " + "x" * 200 for i in range(6)])
    chunks = chunk_text(text, max_chars=300)
    assert len(chunks) > 1
    assert all(len(c) <= 300 for c in chunks)
