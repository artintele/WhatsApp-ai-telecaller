"""Org-scoped knowledge fetch — the single retrieval capability.

``knowledge_fetch(query, org_id, top_k, filters)`` embeds the query and returns
grounded chunks (with source citations) from one org's vector store. It is:
  * industry-agnostic — no vertical/domain assumptions; ``filters`` is a generic map;
  * strictly org-isolated — the store filters by ``org_id`` AND ``knowledge_fetch``
    re-checks every returned chunk's ``org_id`` (defense in depth), so one org can
    never read another's knowledge even if a store impl is buggy.

Used both by the RAG pipeline (internal tool) and the authenticated knowledge API.
This is the only place retrieval lives — nothing duplicates it.

Phase: 5.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.rag.llm_clients import Embedder


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


@dataclass(slots=True)
class Citation:
    source: str | None = None
    title: str | None = None
    source_uri: str | None = None
    chunk_index: int | None = None


@dataclass(slots=True)
class Chunk:
    content: str
    score: float
    org_id: str = ""
    title: str | None = None
    source: str | None = None
    source_uri: str | None = None
    chunk_index: int | None = None
    language: str | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def citation(self) -> Citation:
        return Citation(self.source, self.title, self.source_uri, self.chunk_index)


@dataclass(slots=True)
class KnowledgeResult:
    query: str
    org_id: str
    chunks: list[Chunk]


class KnowledgeStore(Protocol):
    async def search(
        self, *, org_id: str, embedding: list[float], top_k: int, filters: dict
    ) -> list[Chunk]: ...


class InMemoryKnowledgeStore:
    """Dev/test store. Org isolation enforced in ``search``."""

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []

    def add(self, *, org_id: str, content: str, embedding: list[float], title: str | None = None,
            source: str | None = None, source_uri: str | None = None, chunk_index: int | None = None,
            language: str | None = None, metadata: dict | None = None) -> None:
        self._rows.append({
            "org_id": org_id, "content": content, "embedding": embedding, "title": title,
            "source": source, "source_uri": source_uri, "chunk_index": chunk_index,
            "language": language, "metadata": metadata or {},
        })

    @staticmethod
    def _matches(row: dict, filters: dict) -> bool:
        for key, value in filters.items():
            if row.get(key) == value or row["metadata"].get(key) == value:
                continue
            return False
        return True

    async def search(self, *, org_id: str, embedding: list[float], top_k: int, filters: dict) -> list[Chunk]:
        hits = [
            Chunk(content=r["content"], score=cosine_similarity(embedding, r["embedding"]),
                  org_id=r["org_id"], title=r["title"], source=r["source"], source_uri=r["source_uri"],
                  chunk_index=r["chunk_index"], language=r["language"], metadata=dict(r["metadata"]))
            for r in self._rows
            if r["org_id"] == org_id and self._matches(r, filters)  # strict org scope
        ]
        hits.sort(key=lambda c: c.score, reverse=True)
        return hits[:top_k]


class PgVectorKnowledgeStore:
    """Production store over kb_chunk (pgvector), filtered by org_id."""

    _ALLOWED_FILTERS = {"vertical", "language", "source"}

    def __init__(self, session: Any) -> None:
        self._session = session

    async def search(self, *, org_id: str, embedding: list[float], top_k: int, filters: dict) -> list[Chunk]:
        from sqlalchemy import select

        from app.db.models.kb_chunk import KBChunk

        distance = KBChunk.embedding.cosine_distance(embedding).label("distance")
        stmt = select(KBChunk, distance).where(KBChunk.org_id == org_id)
        for key, value in (filters or {}).items():
            if key in self._ALLOWED_FILTERS:
                stmt = stmt.where(getattr(KBChunk, key) == value)
        stmt = stmt.order_by(distance).limit(top_k)
        rows = self._session.execute(stmt).all()
        return [
            Chunk(content=c.content, score=1.0 - float(dist), org_id=c.org_id, title=c.title,
                  source=c.source, source_uri=c.source_uri, chunk_index=c.chunk_index, language=c.language)
            for c, dist in rows
        ]


async def knowledge_fetch(
    query: str,
    org_id: str,
    *,
    embedder: Embedder,
    store: KnowledgeStore,
    top_k: int = 4,
    filters: dict | None = None,
    min_score: float = 0.0,
) -> KnowledgeResult:
    """Embed the query and return org-scoped grounded chunks with citations."""
    if not org_id:
        raise ValueError("org_id is required for org-scoped knowledge fetch")
    embedding = (await embedder.embed([query]))[0]
    found = await store.search(org_id=org_id, embedding=embedding, top_k=top_k, filters=filters or {})
    # Defense in depth: never surface another org's chunk, whatever the store returned.
    safe = [c for c in found if c.org_id == org_id and c.score >= min_score]
    return KnowledgeResult(query=query, org_id=org_id, chunks=safe[:top_k])
