"""kb_chunk — RAG knowledge-base chunks with a pgvector embedding.

One row per retrievable chunk. ``org_id`` is the hard tenant-isolation boundary
(retrieval always filters by it); ``vertical`` is just an optional domain filter.
``embedding`` is a pgvector column; an HNSW cosine index backs top-k similarity search.

EMBEDDING_DIM is fixed at the migration level and MUST match the runtime
``PGVECTOR_DIM`` setting (and the embedding model's output dimension). It is a
module constant rather than read from settings so this model imports without any
environment configured.

Phase: 1.
"""

from __future__ import annotations

import math

from pgvector.sqlalchemy import Vector
from sqlalchemy import Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin

# Must match PGVECTOR_DIM (text-embedding-3-large @ 1024 dims by default).
EMBEDDING_DIM = 1024


def fit_embedding(embedding: list[float], dim: int = EMBEDDING_DIM) -> list[float]:
    """Truncate/pad to EMBEDDING_DIM and L2-normalize, so any embedder's output
    (Gemini's is MRL-trained and larger; OpenAI's varies by model) fits the
    fixed-width pgvector column and cosine distances stay meaningful. The ONE
    place this happens — every writer into kb_chunk must route through it."""
    v = list(embedding[:dim])
    v += [0.0] * (dim - len(v))
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


class KBChunk(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "kb_chunk"

    # Tenant isolation boundary — every retrieval filters by org_id.
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="default")
    vertical: Mapped[str] = mapped_column(String(32), nullable=False)
    # Source document identifier and optional locator (path/url).
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    source_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)

    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    __table_args__ = (
        Index("ix_kb_chunk_org_id", "org_id"),
        Index("ix_kb_chunk_vertical", "vertical"),
        Index(
            "ix_kb_chunk_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
