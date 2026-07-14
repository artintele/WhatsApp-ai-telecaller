"""Tests for Indic-language detection, LMS/HMIS calendar providers, and the pilot."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.antiban.gate import Disposition
from app.bsp.providers.mock import MockBSP
from app.rag import language as lang
from app.rag.compose import build_system_prompt, get_persona
from app.rag.fetch import Chunk
from app.scheduling.calendar_providers import (
    MockCalendarProvider,
    RestCalendarProvider,
    get_calendar_provider,
    provider_for_vertical,
)
from scripts.pilot import _opted_in_contact, _warmed_number, run_pilot


# --- Indic language detection ----------------------------------------------

def test_detects_each_indic_script():
    cases = {
        "আপনার কোর্সের ফি কত?": lang.BENGALI,        # Bengali
        "உங்கள் படிப்பின் கட்டணம் என்ன?": lang.TAMIL,   # Tamil
        "మీ కోర్సు ఫీజు ఎంత?": lang.TELUGU,           # Telugu
        "ನಿಮ್ಮ ಕೋರ್ಸ್ ಶುಲ್ಕ ಎಷ್ಟು?": lang.KANNADA,    # Kannada
        "നിങ്ങളുടെ കോഴ്സ് ഫീസ് എത്ര?": lang.MALAYALAM, # Malayalam
        "તમારા કોર્સની ફી કેટલી છે?": lang.GUJARATI,    # Gujarati
        "ਤੁਹਾਡੇ ਕੋਰਸ ਦੀ ਫੀਸ ਕਿੰਨੀ ਹੈ?": lang.PUNJABI,  # Gurmukhi
        "ଆପଣଙ୍କ କୋର୍ସର ଫିସ୍ କେତେ?": lang.ODIA,        # Odia
    }
    for text, code in cases.items():
        assert lang.detect(text) == code, text


def test_marathi_vs_hindi_share_devanagari():
    assert lang.detect("तुमच्या कोर्सची फी काय आहे?") == lang.MARATHI   # Marathi markers
    assert lang.detect("आपके कोर्स की फीस कितनी है?") == lang.HINDI     # plain Hindi
    assert "mr" in lang.INDIC_LANGUAGES and len(lang.INDIC_LANGUAGES) >= 10


def test_english_and_hinglish_unchanged():
    assert lang.detect("what is the fee?") == lang.ENGLISH
    assert lang.detect("fees kitni hai?") == lang.HINGLISH


def test_compose_instructs_reply_in_detected_language():
    ctx = [Chunk(content="Course fee is 4999.", score=1.0, title="Fee")]
    sys = build_system_prompt(get_persona("education"), lang.TAMIL, ctx)
    assert "Reply ONLY in Tamil" in sys


# --- calendar providers -----------------------------------------------------

def test_calendar_factory_selects_lms_and_hmis():
    lms = get_calendar_provider("lms", base_url="https://lms.example", token_provider=lambda: "t")
    hmis = get_calendar_provider("hmis", base_url="https://hmis.example", token_provider=lambda: "t")
    assert isinstance(lms, RestCalendarProvider) and lms.system == "lms"
    assert isinstance(hmis, RestCalendarProvider) and hmis.system == "hmis"
    assert isinstance(get_calendar_provider("mock"), MockCalendarProvider)
    with pytest.raises(ValueError):
        get_calendar_provider("nope")


def test_provider_for_vertical_mapping():
    assert provider_for_vertical("education") == "lms"
    assert provider_for_vertical("bfsi") == "hmis"


# --- pilot ------------------------------------------------------------------

async def test_pilot_dry_run_sends_one_template():
    bsp = MockBSP()
    contact = _opted_in_contact("919812345678", "education")
    number = _warmed_number("PILOT")

    now = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)  # inside 08:00–21:00
    result = await run_pilot(contact=contact, number=number, bsp=bsp,
                             template_name="appointment_reminder_24h", language="hi", now=now)

    assert result.disposition is Disposition.SENT
    assert len(bsp.sent) == 1 and bsp.sent[0]["type"] == "template"
