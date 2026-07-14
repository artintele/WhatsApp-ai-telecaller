"""
The 'brain' — a fast, low-latency LLM that generates the agent's words.

Why this is NOT Sarvam: Sarvam's chat models (sarvam-30b / sarvam-105b) are
reasoning models that spend 6-13s "thinking" before emitting a single word, and
the reasoning cannot be disabled. That is fatal for a live phone call. The voice
(Bulbul TTS) and ears (Saaras STT) stay Sarvam — only the text generation is
delegated to a fast non-reasoning model so the caller hears a reply in ~1s.

Default brain: Groq's Llama 3.3 70B via its OpenAI-compatible endpoint
(~250ms to first token, free tier, no billing setup). To swap providers, set
LLM_BASE_URL / LLM_MODEL / LLM_API_KEY to any OpenAI-compatible streaming API
(Gemini, OpenAI, etc.) — the streaming contract below is identical for all of them.
Examples:
  Groq (default): GROQ_API_KEY=gsk_...  LLM_MODEL=llama-3.3-70b-versatile
  Gemini:         LLM_API_KEY=AIza...   LLM_MODEL=gemini-2.0-flash \\
                  LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
"""

import os
import json

import httpx

# Any of these env names supplies the key. Explicit LLM_API_KEY wins so you can
# point at Gemini even while GROQ_API_KEY is still set.
LLM_API_KEY = (os.environ.get("LLM_API_KEY", "").strip()
               or os.environ.get("GEMINI_API_KEY", "").strip()
               or os.environ.get("GROQ_API_KEY", "").strip())
LLM_MODEL = os.environ.get("LLM_MODEL", "llama-3.3-70b-versatile").strip()
LLM_BASE_URL = os.environ.get(
    "LLM_BASE_URL",
    "https://api.groq.com/openai/v1",
).strip().rstrip("/")
# For "thinking" models (Gemini 2.5 Flash) set LLM_REASONING_EFFORT=none to turn
# reasoning off — otherwise they're slow and truncate. Empty = omit the param.
LLM_REASONING_EFFORT = os.environ.get("LLM_REASONING_EFFORT", "").strip()


def configured() -> bool:
    return bool(LLM_API_KEY)


async def llm_stream(messages, max_tokens: int = 300, temperature: float = 0.5):
    """Yield reply text deltas from the fast LLM as they stream in.

    An async generator so the caller can pipe sentences into TTS the moment
    they're complete, instead of waiting for the whole answer.
    """
    if not LLM_API_KEY:
        yield ("I'm not fully set up to chat yet, but someone from our team "
               "will call you back shortly.")
        return

    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    if LLM_REASONING_EFFORT:
        payload["reasoning_effort"] = LLM_REASONING_EFFORT
    headers = {"Authorization": f"Bearer {LLM_API_KEY}",
               "Content-Type": "application/json"}

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            async with client.stream("POST", f"{LLM_BASE_URL}/chat/completions",
                                     headers=headers, json=payload) as r:
                if r.status_code != 200:
                    body = (await r.aread())[:200]
                    print(f"[brain] LLM error {r.status_code}: {body!r}")
                    yield "Sorry, I'm having a little trouble right now."
                    return
                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        j = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    choices = j.get("choices") or []
                    if not choices:
                        continue
                    piece = (choices[0].get("delta") or {}).get("content")
                    if piece:
                        yield piece
    except Exception as e:
        print(f"[brain] stream failed: {e}")
        yield "Sorry, I'm having a little trouble right now."
