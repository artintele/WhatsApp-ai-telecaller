"""Embed normalized docs and write them into kb_chunk, with provenance + dedupe.

Dedupe key = sha256(org_id + normalized chunk text). A chunk already present for the
org (same hash) is skipped, so re-ingesting the same URL/file is idempotent.

``KnowledgeWriter`` is a Protocol: the in-memory writer reuses
``InMemoryKnowledgeStore`` (so ingested chunks are immediately retrievable by the same
``knowledge_fetch`` used everywhere); the DB writer inserts ``kb_chunk`` rows.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.ingestion.base import NormalizedDoc
from app.ingestion.chunker import chunk_text
from app.rag.llm_clients import Embedder


def _hash(org_id: str, text: str) -> str:
    return hashlib.sha256(f"{org_id}\x00{text.strip().lower()}".encode()).hexdigest()


@dataclass(slots=True)
class WriteResult:
    written: int
    skipped: int  # deduped


@runtime_checkable
class KnowledgeWriter(Protocol):
    async def write(self, *, org_id: str, doc: NormalizedDoc, vertical: str = "general",
                    max_chars: int = 800) -> WriteResult: ...


class _BaseWriter:
    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder

    async def write(self, *, org_id: str, doc: NormalizedDoc, vertical: str = "general",
                    max_chars: int = 800) -> WriteResult:
        chunks = chunk_text(doc.text, max_chars=max_chars)
        if not chunks:
            return WriteResult(0, 0)
        written = skipped = 0
        embeddings = await self._embedder.embed(chunks)
        for idx, (content, emb) in enumerate(zip(chunks, embeddings)):
            digest = _hash(org_id, content)
            if self._exists(org_id, digest):
                skipped += 1
                continue
            self._persist(
                org_id=org_id, vertical=vertical, content=content, embedding=emb,
                title=doc.source, source=doc.source, source_uri=doc.source_uri,
                chunk_index=idx, language=doc.language,
                metadata={**doc.metadata, "content_hash": digest},
            )
            written += 1
        return WriteResult(written, skipped)

    # subclasses implement these
    def _exists(self, org_id: str, digest: str) -> bool: ...
    def _persist(self, **kw: Any) -> None: ...


class InMemoryKnowledgeWriter(_BaseWriter):
    """Writes into an ``InMemoryKnowledgeStore`` so chunks are instantly retrievable."""

    def __init__(self, embedder: Embedder, store: Any) -> None:
        super().__init__(embedder)
        self._store = store
        self._seen: set[str] = set()

    def _exists(self, org_id: str, digest: str) -> bool:
        return digest in self._seen

    def _persist(self, **kw: Any) -> None:
        self._seen.add(kw["metadata"]["content_hash"])
        kw.pop("vertical", None)  # InMemoryKnowledgeStore.add has no vertical column
        self._store.add(**kw)


class DbKnowledgeWriter(_BaseWriter):
    """Inserts kb_chunk rows (org-scoped). Dedupe checks the content_hash in attributes.

    Self-contained like the other production stores (DbBusinessProfiles,
    DbAutomationStore, ...): opens its own ``session_scope()`` per write rather
    than taking an injected session, so a single long-lived instance (the
    ingestion service is a process-wide singleton) is safe under uvicorn's
    threadpool.
    """

    def __init__(self, embedder: Embedder) -> None:
        super().__init__(embedder)

    def _exists(self, org_id: str, digest: str) -> bool:
        from sqlalchemy import select

        from app.db.models.kb_chunk import KBChunk
        from app.db.session import session_scope

        stmt = (
            select(KBChunk.id)
            .where(KBChunk.org_id == org_id,
                   KBChunk.attributes["content_hash"].astext == digest)
            .limit(1)
        )
        with session_scope() as s:
            return s.execute(stmt).first() is not None

    def _persist(self, **kw: Any) -> None:
        from app.db.models.kb_chunk import KBChunk, fit_embedding
        from app.db.session import session_scope

        with session_scope() as s:
            s.add(KBChunk(
                org_id=kw["org_id"], vertical=kw["vertical"], content=kw["content"],
                embedding=fit_embedding(kw["embedding"]), title=kw["title"],
                source=kw["source"], source_uri=kw["source_uri"],
                chunk_index=kw["chunk_index"], language=kw["language"],
                attributes=kw["metadata"],
            ))
