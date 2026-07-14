"""Tests for the AI sales agent: pitch grounding + buy-intent logging."""

from __future__ import annotations

from types import SimpleNamespace

from app.rag.fetch import InMemoryKnowledgeStore
from app.rag.router_model import Generation
from app.sales.agent import SalesAgent
from app.sales.catalog import index_product
from app.sales.events import InMemoryEventSink
from app.sales.intent import DEFAULT_THRESHOLD
from app.services.crm import InMemoryCRM

P1 = {"id": "p1", "org_id": "orgS", "name": "Starter Plan", "description": "Good for individuals",
      "features": ["email support"], "price": "4999", "currency": "₹", "is_active": True, "sku": "S1"}
P2 = {"id": "p2", "org_id": "orgS", "name": "Pro Plan", "description": "For teams",
      "features": ["priority support"], "price": "9999", "currency": "₹", "is_active": True, "sku": "S2"}
P_INACTIVE = {"id": "p3", "org_id": "orgS", "name": "Legacy Plan", "description": "Discontinued",
              "features": [], "price": "111111", "currency": "₹", "is_active": False, "sku": "S3"}


class ConstEmbedder:
    async def embed(self, texts):
        return [[1.0] for _ in texts]


class RecordingRouter:
    def __init__(self):
        self.calls = []

    async def generate(self, *, system, user, query=None, intent=None, temperature=0.3):
        self.calls.append(system)
        return Generation(text="Here's a plan that fits — want me to set it up?", tier="routine")


def _catalog():
    store = InMemoryKnowledgeStore()
    for p in (P1, P2, P_INACTIVE):
        index_product(store, product=p, embedding=[1.0])
    return store


def _contact():
    return SimpleNamespace(id="c1")


def _agent(store, router, *, crm=None, events=None, threshold=DEFAULT_THRESHOLD):
    return SalesAgent(embedder=ConstEmbedder(), store=store, router=router, crm=crm, events=events,
                      intent_threshold=threshold, top_k=4, min_score=0.0)


# --- pitch grounding --------------------------------------------------------

async def test_pitch_grounded_in_active_catalog_only():
    router = RecordingRouter()
    res = await _agent(_catalog(), router).pitch("I need a plan", org_id="orgS", contact=_contact())

    assert res.grounded is True
    assert res.product_id in {"p1", "p2"}                 # an ACTIVE product
    system = router.calls[0]
    assert "Answer ONLY using the CONTEXT" in system      # grounding rule present
    assert "Starter Plan" in system and "4999" in system  # real catalog data
    assert "Legacy Plan" not in system and "111111" not in system  # inactive excluded
    # citations point back at real catalog entries
    assert res.citations and res.citations[0].source == "catalog"


async def test_no_catalog_match_does_not_hallucinate():
    router = RecordingRouter()
    empty = InMemoryKnowledgeStore()  # this org has no products
    res = await _agent(empty, router).pitch("do you have anything for me?", org_id="orgEmpty",
                                            contact=_contact())

    assert res.grounded is False
    assert res.product_id is None
    assert router.calls == []  # model NEVER invoked -> cannot invent a product/price


# --- buy-intent logging -----------------------------------------------------

async def test_buy_intent_logs_inquiry_and_emits_event():
    crm, events = InMemoryCRM(), InMemoryEventSink()
    res = await _agent(_catalog(), RecordingRouter(), crm=crm, events=events).pitch(
        "I want to buy the starter plan now, take my payment",
        org_id="orgS", contact=_contact(), conversation=SimpleNamespace(id="conv1"),
    )

    assert res.buy_intent is True and res.logged is True
    assert len(crm.sales_inquiries) == 1
    inquiry = crm.sales_inquiries[0]
    assert inquiry["org_id"] == "orgS" and inquiry["product_id"] == "p1"
    assert inquiry["conversation_id"] == "conv1"
    assert any(e["type"] == "lead.intent" and e["payload"]["product_id"] == "p1" for e in events.events)


async def test_low_intent_does_not_log():
    crm, events = InMemoryCRM(), InMemoryEventSink()
    res = await _agent(_catalog(), RecordingRouter(), crm=crm, events=events).pitch(
        "do you have anything?", org_id="orgS", contact=_contact())

    assert res.buy_intent is False and res.logged is False
    assert crm.sales_inquiries == [] and events.events == []


async def test_intent_threshold_is_tunable():
    q = "I'm interested in your plan"  # 'interested' -> score 0.45
    strict = await _agent(_catalog(), RecordingRouter(), crm=InMemoryCRM(), threshold=0.95).pitch(
        q, org_id="orgS", contact=_contact())
    assert strict.buy_intent is False and strict.logged is False

    crm = InMemoryCRM()
    loose = await _agent(_catalog(), RecordingRouter(), crm=crm, threshold=0.3).pitch(
        q, org_id="orgS", contact=_contact())
    assert loose.buy_intent is True and loose.logged is True
    assert len(crm.sales_inquiries) == 1


# --- language-aware ---------------------------------------------------------

async def test_pitch_is_language_aware():
    router = RecordingRouter()
    res = await _agent(_catalog(), router).pitch("உங்கள் திட்டம் என்ன?", org_id="orgS", contact=_contact())
    assert res.language == "ta"
    assert "Reply ONLY in Tamil" in router.calls[0]
