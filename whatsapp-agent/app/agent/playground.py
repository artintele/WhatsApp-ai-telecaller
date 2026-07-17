"""Playground — an operator chats with their own org's agent in a sandbox.

Same brain + KB as production, but it NEVER touches the BSP / anti-ban gate, so
nothing is sent to a real customer. It answers from the org's own ``kb_chunk`` via
the shared ``knowledge_fetch`` (strict org isolation). A ``responder`` may be injected
to use the real LLM brain; without one it returns a deterministic grounded answer from
the retrieved chunks (used in MOCK mode + tests).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app.rag.fetch import Citation, knowledge_fetch


@dataclass(slots=True)
class PlaygroundReply:
    reply: str
    grounded: bool
    sent: bool  # always False — sandbox never sends externally
    citations: list[Citation] = field(default_factory=list)


def _grounded_from_chunks(query: str, chunks: list) -> str:
    if not chunks:
        return "I don't have information on that yet — please add it during onboarding."
    top = chunks[0].content.strip()
    return f"Based on our information: {top}"


class PlaygroundService:
    """Org-scoped sandbox chat. ``responder(query, chunks) -> str`` plugs in the real
    brain; omitted => deterministic grounded summary."""

    def __init__(self, *, embedder: Any, store: Any, top_k: int = 4,
                 responder: Callable[[str, list, str], Awaitable[str]] | None = None) -> None:
        self._embedder = embedder
        self._store = store
        self._top_k = top_k
        self._responder = responder

    async def chat(self, *, org_id: str, text: str, history: list[dict] | None = None,
                   extra_system: str = "") -> PlaygroundReply:
        fetched = await knowledge_fetch(text, org_id=org_id, embedder=self._embedder,
                                        store=self._store, top_k=self._top_k)
        chunks = fetched.chunks
        if self._responder is not None:
            # extra_system rides only when set, so injected fakes with the plain
            # (query, chunks, org_id, history) signature keep working.
            kwargs: dict = {"history": history}
            if extra_system:
                kwargs["extra_system"] = extra_system
            reply = await self._responder(text, chunks, org_id, **kwargs)
        else:
            reply = _grounded_from_chunks(text, chunks)
        # `sent=False` is the invariant: this path has no BSP and calls no gate.
        return PlaygroundReply(reply=reply, grounded=bool(chunks), sent=False,
                               citations=[c.citation for c in chunks])
