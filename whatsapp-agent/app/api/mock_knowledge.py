"""MOCK knowledge store + a deterministic keyword embedder for the knowledge API.

Seeds two orgs so org isolation is demonstrable: an operator scoped to ``org-demo``
must never see ``org-other``'s chunks. No network, no real embeddings.

Phase: 5.
"""

from __future__ import annotations

from app.rag.fetch import InMemoryKnowledgeStore

# Generic, industry-agnostic vocabulary (bag-of-words) for deterministic scoring.
_VOCAB = [
    "course", "fee", "price", "cost", "demo", "trial", "enrol", "refund",
    "loan", "rate", "emi", "kyc", "document", "support", "hours", "policy",
]


def _vec(text: str) -> list[float]:
    low = (text or "").lower()
    return [1.0 if term in low else 0.0 for term in _VOCAB]


class KeywordEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [_vec(t) for t in texts]


def build_mock_knowledge() -> tuple[KeywordEmbedder, InMemoryKnowledgeStore]:
    store = InMemoryKnowledgeStore()
    # --- org-demo knowledge ---
    def seed(**kw):
        store.add(embedding=_vec(kw["content"]), **kw)

    seed(org_id="org-demo", content="The flagship course fee is ₹4,999, payable as EMI.",
         title="Course fee", source="handbook.md", source_uri="kb/org-demo/handbook.md",
         chunk_index=0, language="en")
    seed(org_id="org-demo", content="A free demo/trial session is available before you enrol.",
         title="Free demo", source="handbook.md", source_uri="kb/org-demo/handbook.md",
         chunk_index=1, language="en")
    seed(org_id="org-demo", content="Support hours are 9am–7pm, Monday to Saturday.",
         title="Support hours", source="faq.md", source_uri="kb/org-demo/faq.md",
         chunk_index=0, language="en")
    # --- org-other knowledge (must NEVER surface for org-demo) ---
    seed(org_id="org-other", content="CONFIDENTIAL-ORG-OTHER: loan rate is 8.5% with KYC documents.",
         title="Loan rate", source="globex.md", source_uri="kb/org-other/globex.md",
         chunk_index=0, language="en")
    return KeywordEmbedder(), store
