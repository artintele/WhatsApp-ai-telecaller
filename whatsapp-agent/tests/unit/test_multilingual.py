"""Multilingual RAG: detection across 10+ Indic languages, per-org policy,
code-switch handling, glossary consistency, and per-language round-trip."""

from __future__ import annotations

from app.rag import language as lang
from app.rag.fetch import InMemoryKnowledgeStore
from app.rag.glossary import glossary_prompt, term
from app.rag.language import language_name
from app.rag.pipeline import RagPipeline
from app.rag.router_model import Generation

# One sample per supported language (native script).
SAMPLES = {
    "en": "What is the course fee?",
    "hi": "कोर्स की फीस कितनी है?",
    "ta": "உங்கள் படிப்பின் கட்டணம் என்ன?",
    "te": "మీ కోర్సు ఫీజు ఎంత?",
    "kn": "ನಿಮ್ಮ ಕೋರ್ಸ್ ಶುಲ್ಕ ಎಷ್ಟು?",
    "bn": "আপনার কোর্সের ফি কত?",
    "mr": "तुमच्या कोर्सची फी काय आहे?",
    "gu": "તમારા કોર્સની ફી કેટલી છે?",
    "ml": "നിങ്ങളുടെ കോഴ്സ് ഫീസ് എത്ര?",
    "pa": "ਤੁਹਾਡੇ ਕੋਰਸ ਦੀ ਫੀਸ ਕਿੰਨੀ ਹੈ?",
    "or": "ଆପଣଙ୍କ କୋର୍ସର ଫିସ୍ କେତେ?",
}


# --- detection --------------------------------------------------------------

def test_detects_all_supported_languages():
    assert len(lang.INDIC_LANGUAGES) >= 10
    for code, sample in SAMPLES.items():
        assert lang.detect(sample) == code, sample
    assert lang.detect("fees kitni hai?") == lang.HINGLISH


# --- per-org configurable language set --------------------------------------

def test_org_language_policy_resolves_within_active_set():
    lang.set_org_languages("org-south", {lang.ENGLISH, lang.TAMIL, lang.HINDI}, default=lang.ENGLISH)
    assert lang.active_languages("org-south") == frozenset({"en", "ta", "hi"})
    assert lang.resolve_language("ta", "org-south") == "ta"          # in set -> kept
    assert lang.resolve_language("bn", "org-south") == "en"          # not in set -> default
    assert lang.resolve_language("hinglish", "org-south") == "hi"    # hinglish -> Hindi (served)
    # Unknown org -> default policy allows everything.
    assert lang.resolve_language("bn", "org-unknown") == "bn"


# --- code-switch ------------------------------------------------------------

def test_code_switch_detection():
    tamil_mix = lang.analyze("I want தமிழ் classes")
    assert tamil_mix.language == "ta" and tamil_mix.code_switched is True

    hindi_mix = lang.analyze("mujhe course की fees chahiye")
    assert hindi_mix.language == "hi" and hindi_mix.code_switched is True

    pure_en = lang.analyze("what is the fee")
    assert pure_en.language == "en" and pure_en.code_switched is False

    hinglish = lang.analyze("course ki fees kitni hai")
    assert hinglish.language == "hinglish" and hinglish.code_switched is True


# --- glossary consistency ---------------------------------------------------

def test_product_terms_consistent_across_languages():
    for code in ["en", "hi", "ta", "bn", "or", "ml"]:
        # Brand/acronym terms never change, whatever the language.
        assert term("Artintele", code) == "Artintele"
        assert term("EMI", code) == "EMI"
        block = glossary_prompt(code)
        assert "Artintele" in block and "EMI" in block


# --- per-language round-trip through the pipeline ---------------------------


class ConstEmbedder:
    async def embed(self, texts):
        return [[1.0] for _ in texts]  # constant vector -> the seeded chunk always matches


class RecordingRouter:
    def __init__(self):
        self.calls = []

    async def generate(self, *, system, user, query=None, intent=None, temperature=0.3):
        self.calls.append(system)
        return Generation(text="grounded reply", tier="routine")


def _pipeline(router):
    store = InMemoryKnowledgeStore()
    store.add(org_id="org-ml", content="The course fee is 4999.", embedding=[1.0],
              title="Fee", source="kb.md")
    return RagPipeline(embedder=ConstEmbedder(), store=store, router=router, top_k=2, min_score=0.0)


async def test_each_language_round_trips_through_pipeline():
    for code in ["en", "hi", "ta", "bn"]:
        router = RecordingRouter()
        result = await _pipeline(router).answer(SAMPLES[code], org_id="org-ml")
        assert result.language == code
        assert result.grounded is True
        # The model was instructed to reply in that language.
        assert language_name(code) in router.calls[0]


async def test_code_switch_round_trips_and_is_flagged():
    router = RecordingRouter()
    result = await _pipeline(router).answer("I want தமிழ் demo", org_id="org-ml")
    assert result.language == "ta" and result.code_switched is True
    assert "code-switched" in router.calls[0]
