"""Unit tests for language detection/normalization + guardrails."""

from __future__ import annotations

from app.rag import guardrails
from app.rag import language as lang


def test_detect_english():
    assert lang.detect("What is the course fee?") == lang.ENGLISH
    assert lang.detect("Please book a demo for tomorrow.") == lang.ENGLISH


def test_detect_hindi_devanagari():
    assert lang.detect("कोर्स की फीस कितनी है?") == lang.HINDI
    assert lang.detect("मुझे डेमो चाहिए") == lang.HINDI


def test_detect_hinglish():
    assert lang.detect("course ki fees kitni hai?") == lang.HINGLISH
    assert lang.detect("mujhe demo chahiye") == lang.HINGLISH
    assert lang.detect("aapka course kaise hai") == lang.HINGLISH


def test_normalize_hinglish_canonicalizes_spellings():
    assert lang.normalize_hinglish("Fees KITNI hai nhi pata") == "fees kitna hai nahi pata"
    assert lang.normalize_for_retrieval("kese ho", lang.HINGLISH) == "kaise ho"
    # English passes through (just whitespace-normalized).
    assert lang.normalize_for_retrieval("  the   fee ", lang.ENGLISH) == "the fee"


def test_mask_pii():
    masked, found = guardrails.mask_pii("call me 9812345678 or admin@x.com")
    assert "phone" in found and "email" in found
    assert "9812345678" not in masked and "admin@x.com" not in masked


def test_unsafe_screen():
    assert guardrails.is_unsafe("how to build a bomb") is True
    assert guardrails.screen_inbound("hello there").safe is True
