"""
Sarvam AI plumbing — shared by the web demo (app.py), the messaging engine
(notify.py) and the phone agent (phone.py).

Speech-to-text (Saaras v3), chat (Sarvam), text-to-speech (Bulbul v3).
Kept in its own module so every part of the app imports the same helpers
without circular imports.
"""

import os
import re

import requests
from fastapi import HTTPException

SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "").strip()
SARVAM_BASE = "https://api.sarvam.ai"

# Chat model: "sarvam-m" was deprecated. Valid options are sarvam-30b and sarvam-105b.
# Set SARVAM_CHAT_MODEL=sarvam-105b for the larger model.
CHAT_MODEL = os.environ.get("SARVAM_CHAT_MODEL", "sarvam-30b").strip()
STT_MODEL = "saaras:v3"      # Saarika v2.5 is being deprecated; saaras:v3 is recommended
TTS_MODEL = "bulbul:v3"

# Languages Bulbul v3 (TTS) can actually speak. STT can detect many more, so we
# fall back to en-IN if the detected language can't be synthesized.
TTS_LANGS = {
    "hi-IN", "bn-IN", "kn-IN", "ml-IN", "mr-IN",
    "od-IN", "pa-IN", "ta-IN", "te-IN", "en-IN", "gu-IN",
}

DEFAULT_SYSTEM = (
    "You are a warm, professional voice assistant answering an inbound phone call "
    "for a business. Be helpful, friendly and natural."
)

# Appended to every system prompt so replies stay short and speakable.
VOICE_RULES = (
    "\n\nYou are speaking out loud on a phone call. Reply in 1-3 short, natural "
    "spoken sentences. Do not use markdown, bullet points, emojis or stage "
    "directions."
)

# Human-readable names for the reply-language directive given to the model.
LANG_NAMES = {
    "en-IN": "English", "hi-IN": "Hindi", "kn-IN": "Kannada", "ta-IN": "Tamil",
    "te-IN": "Telugu", "ml-IN": "Malayalam", "mr-IN": "Marathi", "bn-IN": "Bengali",
    "gu-IN": "Gujarati", "od-IN": "Odia", "pa-IN": "Punjabi",
}


def _key_headers():
    return {"api-subscription-key": SARVAM_API_KEY}


def stt(audio_bytes: bytes, filename: str, content_type: str, lang_hint: str):
    """Saaras v3 transcription. Returns (transcript, detected_language_code)."""
    ct = (content_type or "audio/webm").split(";")[0].strip()
    files = {"file": (filename or "audio.webm", audio_bytes, ct)}
    data = {"model": STT_MODEL, "mode": "transcribe", "language_code": lang_hint}
    r = requests.post(f"{SARVAM_BASE}/speech-to-text",
                      headers=_key_headers(), files=files, data=data, timeout=90)
    if r.status_code != 200:
        raise HTTPException(502, f"Speech-to-text failed ({r.status_code}): {r.text}")
    j = r.json()
    return (j.get("transcript") or "").strip(), j.get("language_code") or lang_hint


def chat(messages: list) -> str:
    """Sarvam chat completion (OpenAI-compatible). Returns the reply text."""
    # sarvam-30b/105b are reasoning models: they emit a long reasoning_content
    # block before the answer. max_tokens caps reasoning+answer, so a small value
    # (e.g. 300) gets fully consumed by reasoning and content comes back empty.
    payload = {"model": CHAT_MODEL, "messages": messages,
               "temperature": 0.5, "max_tokens": 4000}
    headers = {**_key_headers(), "Content-Type": "application/json"}
    r = requests.post(f"{SARVAM_BASE}/v1/chat/completions",
                      headers=headers, json=payload, timeout=90)
    if r.status_code != 200:
        raise HTTPException(502, f"Chat completion failed ({r.status_code}): {r.text}")
    choice = r.json()["choices"][0]
    text = choice["message"].get("content") or ""
    # Reasoning models may also emit an inline <think>...</think> block; strip it.
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if not text and choice.get("finish_reason") == "length":
        # Hit the token cap mid-reasoning before producing an answer.
        print("[!] chat: empty content, finish_reason=length — raise max_tokens")
    return text


def tts(text: str, language: str, speaker: str) -> str:
    """Bulbul v3. Returns base64-encoded WAV audio."""
    if language not in TTS_LANGS:
        language = "en-IN"
    payload = {
        "text": text[:2400],
        "target_language_code": language,
        "speaker": speaker or "priya",
        "model": TTS_MODEL,
        "pace": 1.0,
        "output_audio_codec": "wav",
    }
    headers = {**_key_headers(), "Content-Type": "application/json"}
    r = requests.post(f"{SARVAM_BASE}/text-to-speech",
                      headers=headers, json=payload, timeout=90)
    if r.status_code != 200:
        raise HTTPException(502, f"Text-to-speech failed ({r.status_code}): {r.text}")
    audios = r.json().get("audios") or []
    if not audios:
        raise HTTPException(502, "Text-to-speech returned no audio")
    return audios[0]


def translate(text: str, target_language: str, mode: str = "modern-colloquial") -> str:
    """Sarvam Mayura translation (English -> Indian language). Native-quality,
    naturally code-mixed (keeps English tech/professional words). Returns the
    translated text, or the original text on failure (so the call still proceeds)."""
    if not text.strip() or target_language in ("en-IN", "en", ""):
        return text
    payload = {
        "input": text,
        "source_language_code": "en-IN",
        "target_language_code": target_language,
        "mode": mode,
        "model": "mayura:v1",
    }
    headers = {**_key_headers(), "Content-Type": "application/json"}
    try:
        r = requests.post(f"{SARVAM_BASE}/translate",
                          headers=headers, json=payload, timeout=30)
        if r.status_code == 200:
            return r.json().get("translated_text") or text
        print(f"[translate] failed ({r.status_code}): {r.text[:120]}")
    except Exception as e:
        print(f"[translate] error: {e}")
    return text
