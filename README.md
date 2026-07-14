# WhatsApp + AI Telecaller — Unified AI Front Office

One codebase for a complete AI front office: a **WhatsApp automation agent**
(sales, support, campaigns) working hand-in-hand with **AI telecallers** that
place and receive real phone calls in English and Hindi.

```
                        ┌───────────────────────────┐
  customer on WhatsApp ─▶│  whatsapp-agent/          │
                        │  FastAPI + React console  │
                        │  RAG · triggers · drips   │
                        │  broadcasts · anti-ban    │
                        └────────────┬──────────────┘
                                     │  Voice Bridge (JSON contract)
                     place_call /    │    ▲  call.completed /
                     request_callback▼    │  callback_requested (HMAC webhook)
                        ┌───────────────────────────┐
  customer on the phone─▶│  telecaller-english/      │
                        │  telecaller-hindi/        │
                        │  Twilio · Sarvam · LLM    │
                        └───────────────────────────┘
```

## Repo layout

| Directory | What it is | Stack |
|---|---|---|
| [`whatsapp-agent/`](whatsapp-agent/) | WhatsApp AI front office: RAG chat agent, lead pipeline, When→Then triggers, drip sequences, broadcasts, scheduling — all behind an anti-ban gate on the official WhatsApp Cloud API. Ships a React operator console. | Python 3.11 · FastAPI · PostgreSQL+pgvector · Celery/Redis · React+Vite |
| [`telecaller-english/`](telecaller-english/) | Voice agent (English / auto language): mic or phone audio → Sarvam Saaras STT → LLM → Sarvam Bulbul TTS. Browser demo + Twilio phone calls. | Python · Flask-style app · Sarvam AI · Twilio |
| [`telecaller-hindi/`](telecaller-hindi/) | AI telecaller optimized for flawless Hindi: bypasses Twilio's weak hi-IN speech by piping raw call audio to Sarvam both ways; Gemini as the reasoning brain. | Node.js · Twilio Media Streams · Sarvam · Gemini |

## How they work together

The coupling point is the **Voice Bridge** — a versioned JSON contract
(see [`whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md`](whatsapp-agent/docs/VOICE_BRIDGE_CONTRACT.md)).
Neither side imports the other's internals:

- **WhatsApp → Voice**: the WhatsApp agent asks a telecaller to
  `place_call` / `request_callback` (Bearer-authenticated REST).
- **Voice → WhatsApp**: the telecaller reports `call.completed` /
  `callback_requested` to `POST /api/webhooks/voice` (HMAC-SHA256 signed,
  idempotent on `event_id`).
- Call outcomes (`appointment_booked`, `callback_later`, `not_interested`, …)
  feed the WhatsApp agent's **Smart Triggers**, which can start follow-up
  sequences or send templates — still subject to consent, the 24-hour window,
  and the anti-ban gate.

Example flow: a lead chats on WhatsApp → qualifies → a trigger requests a
Hindi telecaller call → the call books an appointment → `call.completed`
lands on the webhook → a trigger sends the WhatsApp confirmation + T-24h/T-2h
reminders.

## Getting started

Each app runs independently — see its own README:

- [`whatsapp-agent/README.md`](whatsapp-agent/README.md) (+ `ONBOARDING.md`, `docs/`)
- [`telecaller-english/README.md`](telecaller-english/README.md)
- [`telecaller-hindi/README.md`](telecaller-hindi/README.md)

To wire them together, set on the WhatsApp agent side:
`VOICE_AGENT_BASE_URL`, `VOICE_AGENT_API_KEY`, `VOICE_WEBHOOK_SECRET`
(see `whatsapp-agent/.env.example`), and implement/expose the matching
endpoints on the telecaller you deploy.

## Secrets

Nothing in this repo contains real credentials. Every secret is read from
environment variables; `.env` files are git-ignored. Copy the relevant
`.env.example`, fill it locally, never commit it.

## CI

GitHub Actions currently cover `whatsapp-agent/` (tests, migrations,
frontend build, Docker image to GHCR, secret scanning). The telecallers have
no automated tests yet — adding smoke tests for them is an open task.
