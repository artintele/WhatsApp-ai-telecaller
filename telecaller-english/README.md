# Sarvam Live — voice agent demo

A real, unscripted voice conversation running on Sarvam AI. Speak (or type) →
it transcribes → reasons → replies **out loud** in an Indian-language voice.
Built to put in front of a client: edit the agent's role in one box and it
instantly becomes *their* voice agent.

```
mic audio ─▶ Saaras v3 (STT, auto language) ─▶ Sarvam-M/30B (chat) ─▶ Bulbul v3 (TTS) ─▶ plays back
```

The API key lives only on the server. The browser only ever talks to this app.

---

## Run it 

```bash
cd sarvam_live_demo
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export SARVAM_API_KEY="sk_your_key_here"        # from dashboard.sarvam.ai
python app.py
```

Open **http://localhost:8000**, allow the mic, press **Press to talk**, say
something, click again to send. It replies in a female Sarvam voice.

> Mic needs a secure context. `localhost` counts, so it works out of the box.
> If you demo from another device, put it behind HTTPS (e.g. `ngrok http 8000`).

**Chat model:** defaults to `sarvam-30b` (the older `sarvam-m` is deprecated).
For the larger model:
```bash
export SARVAM_CHAT_MODEL="sarvam-105b"
```
These are reasoning models — they think before answering — so the app allows a
large `max_tokens`; you're only billed for tokens actually used.

---

## Running the demo for a client

1. In **Agent setup**, type what the agent should be for *their* business
   (e.g. "You are the front desk for Dr. Rao's clinic — book appointments and
   share timings"). This is the whole pitch: it re-skins live, no redeploy.
2. Set **Reply language** to *Auto-detect* and let them speak Kannada / Hindi /
   English — it answers in the same language with a matched voice.
3. Point at the pipeline strip (Saaras v3 → Sarvam → Bulbul v3) and the live
   millisecond timings so they see it's a real stack, not a recording.
4. The **type-a-line** box is your safety net if the room's mic/network is bad —
   it still speaks the reply.

---

## What's real here

- **STT** `POST https://api.sarvam.ai/speech-to-text` — `saaras:v3`, `mode=transcribe`,
  `language_code=unknown` for auto-detect. (Saarika v2.5 is being deprecated;
  this is the recommended path.)
- **Chat** `POST https://api.sarvam.ai/v1/chat/completions` — OpenAI-compatible,
  `sarvam-m` / `sarvam-30b` / `sarvam-105b`.
- **TTS** `POST https://api.sarvam.ai/text-to-speech` — `bulbul:v3`, returns
  base64 audio. Female voices: priya, kavya, ritu, roopa, shreya (and more).
- All three authenticate with the `api-subscription-key` header.

TTS speaks 11 languages: hi, bn, kn, ml, mr, od, pa, ta, te, gu, en (all `-IN`).
If STT detects a language TTS can't speak, the reply falls back to English.

---

## Lead follow-ups (phone calls + WhatsApp → SMS → Email)

Beyond the live demo, the app runs an automated follow-up workflow for an
education-style use case: add a lead, place an AI phone call, and — when a call
ends or is missed — automatically send a **WhatsApp → SMS → Email** sequence,
each message drafted by Sarvam and personalised to the lead. Manage it all in the
**Leads & automated follow-ups** panel.

**Design: live, per-channel config-gated.** Each channel sends for real the
moment its credentials are present; otherwise that send is recorded as
`not_configured` and the sequence continues. Nothing is faked — so you can run
the whole flow today and light up channels one at a time.

| Module | Role |
|---|---|
| `store.py` | SQLite (`data.db`) — leads, message log, scheduled steps |
| `notify.py` | Twilio SMS/WhatsApp + email adapters, Sarvam drafting, sequence engine + poller |
| `phone.py` | Twilio Voice — outbound call, answer/turn TwiML, missed-call callback, audio hosting |

### Environment variables

| Var | Channel | Notes |
|---|---|---|
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | all Twilio | account credentials |
| `TWILIO_NUMBER` | SMS + Voice | E.164, e.g. `+1415...` |
| `TWILIO_WHATSAPP_FROM` | WhatsApp | e.g. `whatsapp:+14155238886` (sandbox or approved sender) |
| `SENDGRID_API_KEY` + `FROM_EMAIL` | Email | or use SMTP below |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` + `FROM_EMAIL` | Email | alternative to SendGrid |
| `PUBLIC_BASE_URL` | Voice | **required** for phone calls — Twilio must reach the app over HTTPS |
| `INSTITUTION_NAME` | drafting | used in message copy |
| `SEQ_WHATSAPP_MIN` / `SEQ_SMS_MIN` / `SEQ_EMAIL_MIN` | timing | step delays in minutes (default `0/2/5`) |
| `FOLLOWUP_POLL_SEC` | engine | how often the poller checks for due steps (default `15`) |
| `STREAMING_VOICE` | Voice | set `1` for the **low-latency** (~1–1.5s) Media Streams agent; unset = turn-based |
| `GROQ_API_KEY` | Voice (brain) | required when streaming — the fast LLM that generates replies (default provider) |
| `LLM_MODEL` / `LLM_BASE_URL` / `LLM_API_KEY` | Voice (brain) | swap to any OpenAI-compatible LLM (Gemini, OpenAI…); default `llama-3.3-70b-versatile` on Groq |
| `PHONE_LANG` / `PHONE_SPEAKER` | Voice | Bulbul language (`en-IN`) + v3 speaker (`priya`) |
| `PHONE_SYSTEM` / `PHONE_GREETING` | Voice | the agent's persona + opening line |

### Going live — external prerequisites (not code)

- **Deploy** so Twilio can reach `PUBLIC_BASE_URL` over HTTPS (Railway/Fly), or
  tunnel locally with `cloudflared` / `ngrok`. Point your Twilio number's voice
  webhook at `…/twilio/voice/answer`.
- **WhatsApp:** test via the Twilio WhatsApp **Sandbox**; production needs an
  approved sender + a Meta-approved message **template**.
- **SMS to India:** requires **DLT** registration (sender ID + templates).
- **Email:** a SendGrid key or SMTP creds with a **verified** from-address.

---

## Two phone modes

**1. Turn-based** (default) — `<Gather>`/`<Play>` bridge in `phone.py`. Simple,
but ~5–10s per reply because every stage runs sequentially and the Sarvam chat
model is a slow reasoning model. Fine for a first demo, not for real calls.

**2. Low-latency streaming** (`STREAMING_VOICE=1`) — `phone_stream.py` bridges the
call over **Twilio Media Streams** (bidirectional WebSocket at `/twilio/media`)
with everything streamed and overlapped:

```
Twilio ─mulaw 8k→ Saaras STT (VAD) ─text→ Groq Llama 3.3 ─text→ Bulbul TTS ─mulaw 8k→ Twilio
```

Replies start in **~1–1.5s** (measured 0.85s locally) and the caller can **barge
in** (interrupt). Audio formats line up (mu-law 8kHz throughout) so there's no
resampling on the hot path.

> **Why not Sarvam for the brain?** Sarvam's chat models (`sarvam-30b`/`105b`) are
> reasoning models that take **6–13s** to the first word and can't be told to stop
> "thinking" — fatal for live calls. The **voice stays Bulbul** and the **ears stay
> Saaras** (the Indian-language differentiators); only the text generation is
> delegated to a fast non-reasoning LLM (Groq by default). Swap it via `LLM_*` vars.

Local dev note: the Sarvam streaming SDK uses a WebSocket client that needs a CA
bundle — on macOS framework Python, run with `SSL_CERT_FILE=$(python -m certifi)`.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `key ✗ / no key` chip | `export SARVAM_API_KEY=sk_...` then restart `python app.py` |
| `403 invalid_api_key` | Wrong/expired key, or model not enabled on your plan |
| Model not found / deprecated | Use `SARVAM_CHAT_MODEL=sarvam-30b` or `sarvam-105b` (`sarvam-m` is deprecated) |
| Follow-up shows `not_configured` | That channel's env vars aren't set — see the table above |
| Phone call won't connect | Set `PUBLIC_BASE_URL` to a public HTTPS URL Twilio can reach |
| Mic blocked | Use the type box, or serve over HTTPS |
| No reply audio | Some browsers need a click before audio — press talk once first |
