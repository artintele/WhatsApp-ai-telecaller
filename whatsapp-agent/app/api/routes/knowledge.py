"""Authenticated knowledge-fetch endpoint.

Thin HTTP wrapper over the shared ``knowledge_fetch`` capability. The org is taken
from the authenticated session — NOT the request body — so an operator can only ever
read their own org's knowledge (strict isolation).

Phase: 5.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_knowledge, require_operator
from app.api.schemas import KnowledgeFetchRequest, KnowledgeFetchResponse, OperatorOut
from app.rag.fetch import knowledge_fetch

router = APIRouter(tags=["knowledge"])


@router.post("/knowledge/fetch", response_model=KnowledgeFetchResponse)
async def fetch_knowledge(
    body: KnowledgeFetchRequest,
    operator: OperatorOut = Depends(require_operator),
    knowledge=Depends(get_knowledge),
):
    embedder, store = knowledge
    result = await knowledge_fetch(
        body.query, org_id=operator.org_id, embedder=embedder, store=store,
        top_k=body.top_k, filters=body.filters,
    )
    return {
        "query": result.query,
        "org_id": result.org_id,
        "chunks": [
            {
                "content": c.content,
                "score": c.score,
                "language": c.language,
                "citation": {
                    "source": c.source, "title": c.title,
                    "source_uri": c.source_uri, "chunk_index": c.chunk_index,
                },
            }
            for c in result.chunks
        ],
    }
