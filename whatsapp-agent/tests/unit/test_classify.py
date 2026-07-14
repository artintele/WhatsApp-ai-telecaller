"""Tests for emotion/intent classification, escalation, tone, caller-id, CRM logging."""

from __future__ import annotations

import uuid

from app.rag import classify
from app.rag.classify import Emotion
from app.rag.compose import build_system_prompt, escalation_reply, get_persona
from app.rag.pipeline import RagPipeline
from app.rag.fetch import Chunk, InMemoryKnowledgeStore
from app.rag.router_model import Generation
from app.services.crm import InMemoryCRM
from app.verticals.base import get_vertical_config


class RecordingRouter:
    def __init__(self):
        self.calls = []

    async def generate(self, *, system, user, query=None, intent=None, temperature=0.3):
        self.calls.append(system)
        return Generation(text="bot answer", tier="routine")


class NullEmbedder:
    async def embed(self, texts):
        return [[0.0] for _ in texts]


def _contact(**attrs):
    from app.db.models.contact import Contact

    return Contact(id=uuid.uuid4(), wa_id="919812345678", vertical="education",
                   is_opted_in=True, is_unsubscribed=False, attributes=dict(attrs))


def _pipeline(router, crm=None):
    return RagPipeline(embedder=NullEmbedder(), store=InMemoryKnowledgeStore(), router=router, crm=crm)


# --- taxonomy ---------------------------------------------------------------

def test_classify_taxonomy():
    cases = {
        "this is a scam, you cheated me!": Emotion.FRUSTRATED,
        "what's the fee? too expensive": Emotion.PRICE_SENSITIVE,
        "I don't understand how this works, explain": Emotion.CONFUSED,
        "I want to enroll, sign me up": Emotion.READY_TO_BUY,
        "please cancel my subscription and refund": Emotion.CHURN_RISK,
        "I want to end my life": Emotion.DISTRESS,
        "tell me more details": Emotion.INTERESTED,
        "ye to dhokha hai": Emotion.FRUSTRATED,            # romanized Hindi
        "mujhe jankari chahiye": Emotion.INTERESTED,
        "hello": Emotion.NEUTRAL,
    }
    for text, expected in cases.items():
        assert classify.classify(text).emotion is expected, text


def test_escalate_flags_and_intents():
    assert classify.classify("this is fraud").escalate is True
    assert classify.classify("I want to end my life").escalate is True
    assert classify.classify("what is the fee").escalate is False
    assert classify.classify("sign me up").intent == "purchase"


# --- escalation: the check --------------------------------------------------

async def test_frustrated_message_escalates_instead_of_looping():
    router = RecordingRouter()
    crm = InMemoryCRM()
    contact = _contact()
    result = await _pipeline(router, crm).answer(
        "this is a scam, you cheated me!", org_id="org1", vertical="education", contact=contact
    )

    assert result.escalate is True and result.handoff is True
    assert result.emotion == "frustrated"
    assert router.calls == []  # routed to a human, NO further bot turn
    assert result.reason == "handoff:emotion:frustrated"
    # logged to CRM
    assert crm.records[str(contact.id)][-1]["emotion"] == "frustrated"


async def test_distress_escalates_with_gentle_handoff():
    router = RecordingRouter()
    result = await _pipeline(router).answer("I want to end my life", org_id="org1", vertical="education", contact=_contact())
    assert result.escalate is True
    assert result.emotion == "distress"
    assert result.reply == escalation_reply("en", Emotion.DISTRESS)
    assert router.calls == []


async def test_high_value_account_escalates_even_when_interested():
    router = RecordingRouter()
    contact = _contact(high_value=True)
    result = await _pipeline(router, InMemoryCRM()).answer(
        "tell me more details", org_id="org1", vertical="education", contact=contact
    )
    assert result.escalate is True
    assert result.reason == "handoff:high_value"
    assert router.calls == []


async def test_crm_logs_emotion_and_intent():
    crm = InMemoryCRM()
    contact = _contact()
    await _pipeline(RecordingRouter(), crm).answer("tell me more details", org_id="org1", vertical="education", contact=contact)
    record = crm.records[str(contact.id)][-1]
    assert record["emotion"] == "interested" and record["intent"] == "inquiry"
    assert contact.attributes["last_emotion"] == "interested"


# --- honesty + caller identification ---------------------------------------

def test_caller_identification_required_for_bfsi_not_education():
    ctx = [Chunk(content="A loan EMI is ₹8,792.", score=1.0, title="EMI")]
    bfsi = build_system_prompt(get_persona("bfsi"), "en", ctx, vertical_config=get_vertical_config("bfsi"))
    edu = build_system_prompt(get_persona("education"), "en", ctx, vertical_config=get_vertical_config("education"))

    assert "Identify yourself up front" in bfsi
    assert "automated assistant from Artintele" in bfsi
    assert "Identify yourself up front" not in edu
    # honesty rule present in both verticals
    assert "Never claim to be a human" in bfsi and "Never claim to be a human" in edu


def test_tone_conditioned_on_emotion():
    ctx = [Chunk(content="The course fee is ₹4,999.", score=1.0, title="Fee")]
    sys = build_system_prompt(get_persona("education"), "en", ctx, emotion=Emotion.CONFUSED)
    assert "Emotion detected: confused" in sys
    assert "explain simply" in sys
