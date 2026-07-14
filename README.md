# WhatsApp + AI Telecaller — Unified AI Front Office

One codebase for a complete AI front office: a **WhatsApp automation agent**
(sales, support, campaigns) working hand-in-hand with a **bilingual AI
telecaller** that places and receives real phone calls — greeting in English
and switching instantly to Hindi (Hinglish) the moment the caller speaks it.
Kannada is next on the roadmap.

```
                        ┌───────────────────────────┐
  customer on WhatsApp ─▶│  whatsapp-agent/          │
                        │  FastAPI + React console  │
                        │  RAG · triggers · drips   │
                        │  broadcasts · anti-ban    │
                        └────────────┬──────────────┘
              POST /calls,          │      ▲  call.completed / callback_requested
              /callbacks (Bearer)   ▼      │  (HMAC-signed → /api/webhooks/voice)
                        ┌───────────────────────────┐
  customer on the phone─▶│  telecaller/              │
                        │  English + Hindi, auto    │
                        │  language detect          │
                        │  Twilio · Sarvam · Gemini │
                        └───────────────────────────┘
```

## Repo layout

| Directory | What it is | Stack |
|---|---|---|
| [`whatsapp-agent/`](whatsapp-agent/) | WhatsApp AI front office: RAG chat agent, lead pipeline, When→Then triggers, drip sequences, broadcasts, scheduling — all behind an anti-ban gate on the official WhatsApp Cloud API. Ships a React operator console. | Python 3.11 · FastAPI · PostgreSQL+pgvector · Celery/Redis · React+Vite |
| [`telecaller/`](telecaller/) | Bilingual AI telecaller: greets in English, follows the caller's language turn by turn (Saarika STT auto-detect → Gemini with a per-language speech directive → Bulbul TTS). Real-time barge-in, streaming TTS. Implements the Voice Bridge. | Node.js 20 · Twilio Media Streams · Sarvam · Gemini |

## How they work together — the Voice Bridge (implemented)

The coupling point is the **Voice Bridge**, a versioned JSON contract
([`whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md`](whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md)) —
now implemented on **both** sides:

- **WhatsApp → Voice**: Smart Triggers `place_call` / `request_callback` on the
  telecaller (`POST /calls`, `POST /callbacks`; Bearer-authenticated, idempotent
  on `request_id`). The WhatsApp conversation's purpose + summary ride along and
  are injected into the live call agent's prompt; `context.language` can set the
  call's starting language.
- **Voice → WhatsApp**: when a call ends, the telecaller classifies the
  transcript (disposition · intent · summary via Gemini) and posts a signed
  `call.completed` event to `POST /api/webhooks/voice` (HMAC-SHA256,
  idempotent on `event_id`). `callback_later` dispositions also emit
  `callback_requested`. Outcomes feed the WhatsApp agent's Smart Triggers —
  still subject to consent, the 24-hour window, and the anti-ban gate.

Example flow: a lead chats on WhatsApp → qualifies → a trigger places an AI
call → the caller answers in Hindi, the agent switches to Hinglish and books an
appointment → `call.completed {disposition: appointment_booked}` lands on the
webhook → a trigger sends the WhatsApp confirmation + T-24h/T-2h reminders.

## Run the whole stack

```bash
cp whatsapp-agent/.env.example whatsapp-agent/.env   # fill what you have
cp telecaller/.env.example telecaller/.env
docker compose up --build
# WhatsApp console  → http://localhost:8000
# Telecaller        → http://localhost:3000
```

The bridge works fully locally (WA ↔ telecaller API hops need no tunnel).
Real phone calls additionally need Twilio credentials and a public
`PUBLIC_URL` (e.g. ngrok) pointing at the telecaller.

Each app also runs standalone — see
[`whatsapp-agent/README.md`](whatsapp-agent/README.md) and
[`telecaller/README.md`](telecaller/README.md).

## Languages

| Language | Status |
|---|---|
| English (`en-IN`) | ✅ live — default greeting language |
| Hindi (`hi-IN`) | ✅ live — auto-switch when the caller speaks it |
| Kannada (`kn-IN`) | 🔜 planned — one new entry in [`telecaller/server/languages.js`](telecaller/server/languages.js) |

## Secrets

Nothing in this repo contains real credentials. Every secret is read from
environment variables; `.env` files are git-ignored. Copy the relevant
`.env.example`, fill it locally, never commit it.

## CI

GitHub Actions cover both apps: `whatsapp-agent` (pytest, migrations,
frontend build, Docker image to GHCR, secret scanning) and `telecaller`
(node:test suite + Docker build).
