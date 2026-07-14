# 🎙️ AI Telecaller — English + Hindi (bilingual)

An AI telecaller that places (or receives) phone calls and holds a natural
spoken conversation **in whichever language the caller speaks** — it greets in
English, and the moment the caller speaks Hindi it answers in natural Hinglish
(and back again, per turn). Kannada is planned as the next entry in the same
language registry.

| Layer | Provider | Why |
|-------|----------|-----|
| Speech-to-Text | **Sarvam** (Saarika, auto language detect) | Best-in-class Indian-language ASR; detects the spoken language per utterance |
| Text-to-Speech | **Sarvam** (Bulbul) | Natural native voices in both languages |
| Conversation | **Google Gemini** (streaming) | Fast reasoning brain; per-language speech directive |
| Telephony | **Twilio** (Media Streams) | Real-time bidirectional call audio |

Latency engineering (VAD with pre-roll, adaptive noise floor, streaming
sentence-by-sentence TTS, instant barge-in) is documented in
[`DOCUMENTATION.md`](DOCUMENTATION.md).

## How the bilingual switch works

1. The agent greets in `DEFAULT_LANGUAGE` (default `en-IN`).
2. Every caller turn goes to Saarika STT with `language_code=unknown` —
   Sarvam returns the transcript **and the detected language**.
3. The detected language becomes the reply language: the LLM gets that
   language's speech directive (natural Indian English ↔ casual Hinglish)
   and Bulbul speaks in it. Switching is instant and per-turn.
4. Languages live in [`server/languages.js`](server/languages.js) — one entry
   holds the greeting + directive. Adding Kannada later = adding one entry.

## WhatsApp integration (Voice Bridge)

This service implements the voice side of
[`../whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md`](../whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md):

- **`POST /calls`**, **`POST /callbacks`** — the WhatsApp agent asks for an
  outbound AI call (Bearer `VOICE_AGENT_API_KEY`, idempotent on `request_id`).
  The request's purpose + context are injected into the live agent's prompt,
  and `context.language` can pick the starting language per call.
- **`call.completed` / `callback_requested`** — when a call ends (Twilio
  status callback for outbound; stream end for inbound), the transcript is
  classified (disposition / intent / summary) and posted back to the WhatsApp
  agent's `/api/webhooks/voice`, HMAC-SHA256 signed with
  `VOICE_WEBHOOK_SECRET`. Dispositions feed its Smart Triggers.

## Two ways to demo

1. **Browser demo** — no phone required. Open the dashboard, click **Start
   call**, hold the mic, and talk in English or Hindi.
2. **Real phone call** — the dashboard (or the WhatsApp agent via the bridge)
   places an outbound Twilio call. Requires a public tunnel (ngrok) set as
   `PUBLIC_URL`.

## Run it

```bash
cp .env.example .env       # fill in SARVAM_API_KEY + GEMINI_API_KEY (min for the browser demo)
npm ci
npm start                  # http://localhost:3000
```

Tests: `npm test` (node:test; no network, no credentials needed).

Run the **whole front office** (WhatsApp agent + telecaller, bridged):
see the root [`../docker-compose.yml`](../docker-compose.yml).
