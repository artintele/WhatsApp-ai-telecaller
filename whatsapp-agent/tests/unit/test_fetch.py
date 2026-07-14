"""Tests for the shared org-scoped knowledge fetch, including cross-org isolation."""

from __future__ import annotations

import pytest

from app.rag.fetch import Chunk, InMemoryKnowledgeStore, knowledge_fetch


_VOCAB = ["loan", "rate", "course", "fee", "demo"]


def _vec(text):
    low = (text or "").lower()
    return [1.0 if term in low else 0.0 for term in _VOCAB]


class KwEmbedder:
    async def embed(self, texts):
        return [_vec(x) for x in texts]


def _store():
    s = InMemoryKnowledgeStore()
    s.add(org_id="A", content="Org A course fee is 4999", embedding=_vec("course fee"), title="Fee",
          source="a.md", source_uri="kb/a/a.md", chunk_index=0, language="en")
    s.add(org_id="A", content="Org A free demo available", embedding=_vec("demo"), title="Demo",
          source="a.md", chunk_index=1, language="en")
    s.add(org_id="B", content="SECRET-B loan rate is 8.5%", embedding=_vec("loan rate"), title="Loan",
          source="b.md", chunk_index=0, language="en")
    return s


async def test_results_carry_citations():
    res = await knowledge_fetch("course fee", "A", embedder=KwEmbedder(), store=_store(), top_k=3)
    assert res.org_id == "A" and res.chunks
    top = res.chunks[0]
    assert top.citation.source == "a.md"
    assert top.citation.title and top.citation.source_uri == "kb/a/a.md"


async def test_cross_org_isolation():
    store, emb = _store(), KwEmbedder()
    # Query org A with a topic that only org B has — A must still see ONLY its own.
    a = await knowledge_fetch("loan rate", "A", embedder=emb, store=store, top_k=5)
    assert all(c.org_id == "A" for c in a.chunks)
    assert all("SECRET-B" not in c.content for c in a.chunks)
    # Org B can see its own chunk.
    b = await knowledge_fetch("loan rate", "B", embedder=emb, store=store, top_k=5)
    assert any("SECRET-B" in c.content for c in b.chunks)


async def test_defense_in_depth_drops_foreign_chunks():
    """Even if a store impl is buggy and returns another org's chunk, fetch drops it."""

    class LeakyStore:
        async def search(self, *, org_id, embedding, top_k, filters):
            return [Chunk(content="LEAK from B", score=0.99, org_id="B")]

    res = await knowledge_fetch("anything", "A", embedder=KwEmbedder(), store=LeakyStore(), top_k=5)
    assert res.chunks == []  # foreign-org chunk filtered out by knowledge_fetch itself


async def test_requires_org_id():
    with pytest.raises(ValueError):
        await knowledge_fetch("x", "", embedder=KwEmbedder(), store=_store())


async def test_filters_apply():
    res = await knowledge_fetch("course fee", "A", embedder=KwEmbedder(), store=_store(),
                                filters={"language": "en"})
    assert res.chunks and all(c.language == "en" for c in res.chunks)
