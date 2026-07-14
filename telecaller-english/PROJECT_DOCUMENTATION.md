# AI Telecaller — Complete Project Documentation

> A real-time, multilingual AI voice agent that answers/places phone calls, holds a
> natural spoken conversation (Kannada, Hindi, Tamil, Telugu, English + more), and
> then runs an automated WhatsApp → SMS → Email follow-up sequence to the lead.
>
> Live demo: `https://sarvam-voice-production.up.railway.app`
> Repo: `github.com/Chiranth-P/ai-telecaller`

---

## Table of contents
1. [What it is (one paragraph)](#1-what-it-is)
2. [High-level architecture](#2-high-level-architecture)
3. [The real-time call pipeline (how it works, IP/OP at every hop)](#3-the-real-time-call-pipeline)
4. [Why each choice was made (why it works)](#4-why-it-works--design-rationale)
5. [Conversation intelligence (barge-in, backchannels, fillers, memory)](#5-conversation-intelligence)
6. [Multilingual + Kannada voice tuning](#6-multilingual--kannada-voice-tuning)
7. [Codebase — module by module](#7-codebase--module-by-module)
8. [Data model (SQLite)](#8-data-model)
9. [HTTP + WebSocket API surface](#9-api-surface)
10. [Configuration — every environment variable](#10-configuration--environment-variables)
11. [When it works / when it fails (prerequisites & failure modes)](#11-when-it-works--when-it-fails)
12. [Deployment (Railway)](#12-deployment-railway)
13. [Migrating the telephony to Exotel](#13-migrating-to-exotel)
14. [Cost to set up & run (Exotel-based)](#14-cost-model)
15. [Security & secrets](#15-security--secrets)
16. [Testing & verification](#16-testing--verification)
17. [Known limitations & backlog](#17-known-limitations--backlog)

---

## 1. What it is

A phone agent that sounds human. A caller dials a number (or the system dials out to a
lead); the app streams the caller's audio to a speech-to-text engine, feeds the text to
a fast LLM that generates a short spoken reply *in the caller's language*, synthesizes
that reply to speech, and streams it back — all overlapped so the caller hears an answer
in **~1–1.5 seconds**. It supports being interrupted mid-sentence, ignores filler
noises like "hmm/ok", and after the call automatically messages the lead across
WhatsApp/SMS/Email. It is currently wired to **Twilio** for telephony but is designed to
move to **Exotel** (an India carrier) for lower latency and an Indian number.

---

## 2. High-level architecture

```
                         ┌─────────────────────────────────────────────┐
   Caller's phone        │              FastAPI app (app.py)            │
        │                │   Uvicorn ASGI server, single process        │
        │  PSTN voice    │                                              │
        ▼                │   ┌───────────────┐   ┌──────────────────┐  │
 ┌─────────────┐  webhook│   │ phone.py      │   │ phone_stream.py  │  │
 │  Twilio /   │────────▶│   │ (TwiML answer)│──▶│ CallSession      │  │
 │  Exotel     │  wss://  │   └───────────────┘   │  (WebSocket)     │  │
 │ (telephony) │◀───────▶│                        └───────┬──────────┘  │
 └─────────────┘  media   │                               │             │
                          │        ┌──────────────────────┼──────────┐  │
                          │        ▼            ▼          ▼          │  │
                          │   Sarvam STT   Gemini LLM  Sarvam TTS     │  │
                          │  (Saaras v3)  (2.5-flash)  (Bulbul v3)     │  │
                          │        └────── brain.py ────┘  sarvam.py   │  │
                          │                                            │  │
                          │   store.py (SQLite) ── notify.py (WA/SMS/  │  │
                          │                          Email follow-ups) │  │
                          └─────────────────────────────────────────────┘
```

**Three external AI providers, three different jobs:**

| Job | Provider | Model | Why this one |
|---|---|---|---|
| **Ears** (speech → text) | Sarvam | Saaras `saaras:v3` | Best Indian-language + accent STT, streaming, built-in voice-activity detection |
| **Brain** (text → reply) | Google Gemini | `gemini-2.5-flash` | ~0.9 s to first token with thinking disabled; strong at casual Indian-language generation |
| **Voice** (text → speech) | Sarvam | Bulbul `bulbul:v3` | Natural Indian-language TTS; can emit phone-format audio directly |

Telephony (the phone line itself) is a **fourth**, separate concern: **Twilio** today,
**Exotel** planned.

---

## 3. The real-time call pipeline

This is the heart of the system (`phone_stream.py`). Everything streams and overlaps.

### 3.1 Audio formats at every hop (IP/OP)

Formats are deliberately aligned so there is **zero resampling on the hot path**:

| Hop | Input (IP) | Output (OP) | Conversion |
|---|---|---|---|
| Caller → Telephony | Analog voice | G.711 **μ-law, 8 kHz**, base64 in JSON frames | done by carrier |
| Telephony → app (inbound) | μ-law 8 kHz | — | `audioop.ulaw2lin` → **PCM16 8 kHz** for STT |
| app → Sarvam STT | PCM16 8 kHz (base64) | `signal_type` events + `transcript` text | — |
| Gemini brain | chat messages (text) | reply text (streamed token deltas) | — |
| app → Sarvam TTS | reply text | **μ-law 8 kHz** audio (base64) | `output_audio_codec="mulaw"` → **no conversion needed** |
| app → Telephony (outbound) | μ-law 8 kHz | — | sent straight back |

The two clever bits: **inbound** only needs a μ-law→PCM decode (one stdlib call), and
**outbound** needs *nothing* because Bulbul is told to emit μ-law 8 kHz directly. No
audio libraries, no ffmpeg, no resampling latency.

### 3.2 Step-by-step call flow

1. **Call arrives / is placed.** Carrier hits `POST /twilio/voice/answer`.
2. **App returns TwiML** (`phone._stream_twiml`): a `<Connect><Stream>` element pointing
   the carrier at `wss://…/twilio/media`, carrying `lead_id`, `lang`, `speaker` as
   `<Parameter>` custom parameters *(this is the reliable channel — carriers drop the
   `<Stream>` URL query string)*.
3. **Carrier opens a WebSocket** to `/twilio/media`. `CallSession` is created.
4. **`start` event** arrives with `streamSid` + the custom parameters → language and
   speaker are resolved, and the **Saaras STT WebSocket is opened in that language**.
5. **Greeting** is generated by Gemini from the persona/script (so it says the *right*
   intro, e.g. "ನಮಸ್ಕಾರ ಸರ್, BGS Hospital…") and streamed out as speech.
6. **Caller speaks.** Each 20 ms `media` frame is μ-law→PCM decoded and pushed to STT.
7. **STT emits events** (`_stt_reader`):
   - `START_SPEECH` → caller began talking → *maybe* start a barge-in (debounced).
   - `END_SPEECH` → caller stopped.
   - `transcript` → the finalized utterance for the turn.
8. **Reply turn** (`_respond`): the transcript is appended to history → Gemini streams a
   reply → the app splits it into sentences → each sentence is sent to Bulbul TTS → μ-law
   audio streams back to the carrier → caller hears it.
9. **Barge-in:** if the caller talks over the agent (and keeps talking past a debounce
   window), the app sends Twilio a `clear` event to flush queued audio and cancels the
   in-flight Gemini/TTS task.
10. **Marks:** after a reply's audio, the app sends a `mark`; the carrier echoes it when
    playback actually finishes on the phone — that's the true "done speaking" signal.
11. **Hang up:** the WebSocket closes → the post-call **follow-up sequence** fires
    (`notify.start_sequence`), messaging the lead on WhatsApp → SMS → Email.

### 3.3 Concurrency model

`CallSession` runs several `asyncio` tasks at once:
- `_twilio_reader` — reads carrier frames (audio in, marks, stop).
- `_stt_reader` — reads STT events (VAD signals + transcripts).
- `_respond` (per turn) — generates + speaks one reply; owns a `_drain_tts` subtask that
  forwards TTS audio, and an optional latency-gated filler subtask.

Turn identity is tracked with `self._turn_id`, incremented **synchronously** when a reply
starts, so a late "playback finished" mark echo from a previous turn can't corrupt the
current one.

---

## 4. Why it works — design rationale

Every non-obvious decision and the problem it solves:

| Decision | Why |
|---|---|
| **Gemini for the brain, not Sarvam chat** | Sarvam's chat models are *reasoning* models that "think" 6–13 s before the first word — fatal for live calls. Gemini 2.5 Flash with `reasoning_effort=none` replies in ~0.9 s. |
| **Streaming everything (STT/LLM/TTS overlapped)** | A turn-based `<Gather>/<Play>` bridge costs 5–10 s/turn. Streaming + sentence-by-sentence TTS means the agent starts talking before the LLM has finished the sentence → ~1–1.5 s perceived latency. |
| **μ-law 8 kHz end-to-end** | Matches the phone network exactly → no resampling, no audio libs, minimum latency and quality loss. |
| **Custom `<Parameter>` instead of URL query** | Carriers reliably forward `<Parameter>` values on the media stream; they inconsistently forward the `<Stream>` URL's query string. |
| **STT opened *after* the `start` event** | The STT language must be fixed at connect time, and the real language only arrives in the `start` event's custom parameters. |
| **Debounced barge-in** | Firing on `START_SPEECH` instantly meant a caller's "ok/hmm" chopped the agent off. Waiting a short window (`BARGE_DELAY`, default 0.45 s) and only barging if they *keep* talking fixes it. |
| **Backchannel filter** | Short acknowledgements ("ok", "haan", "sari", "ah ha") are recognised and *ignored* so they don't end the agent's turn or trigger a spurious reply (that caused the "I'm listening" loop). |
| **Latency-gated fillers** | A pre-rendered "let me check…" clip plays *only if* the reply hasn't started within ~0.8 s — fast turns get no canned filler, and goodbyes/thanks never get one. |
| **Simple, coherent memory** | The agent records the full reply it generated (or the partial, if genuinely cut off) — a robust memory. (An earlier "estimate exactly what the caller heard" scheme corrupted history and made replies nonsensical; it was reverted.) |
| **`uvicorn(ws_ping_interval=None)`** | Twilio's media WebSocket was being dropped by keepalive pings mid-call; disabling server pings fixed the mid-call drops. |
| **SQLite on a persistent volume** | Leads survive redeploys (`FOLLOWUP_DB=/data/data.db` on a Railway volume). |

---

## 5. Conversation intelligence

The pieces that make it feel human, all in `phone_stream.py`:

- **Barge-in (interrupt the agent):** `START_SPEECH` → `_maybe_bargein` waits
  `BARGE_DELAY` → if the caller is still talking *and* the agent is still speaking →
  `_barge_in()` sends `clear` to the carrier and cancels the reply task.
- **Backchannel ignore:** `_is_backchannel()` matches a multilingual set (`ok, hmm, haan,
  ji, achha, sari, seri, avunu, haudu, …`) plus a short-utterance rule (≤2 words / ≤14
  chars). While the agent speaks, these are dropped; right after a barge-in they're also
  dropped (so a stray "ok" doesn't become a new question).
- **Fillers:** short English acknowledgement clips ("Okay, let me check.", "Sure, one
  moment.") are pre-rendered per call. **Always English** even on a Tamil/Kannada call —
  that's how bilingual Indians actually code-switch, and it avoids awkward regional TTS on
  the filler. Played only when the real reply is slow to start.
- **Memory:** `_commit()` writes the reply to history exactly once — full reply on normal
  completion, partial on barge-in — so Gemini's context always matches reality.
- **End-of-turn marks:** `_send_turn_mark()` + the carrier's mark echo tell the app when
  audio truly finished playing; turn-scoped so stale echoes are ignored.

---

## 6. Multilingual + Kannada voice tuning

**Language handling:** the agent generates *directly* in the target language via Gemini
(no separate translation step) — faster, cheaper, and it hits a natural casual register
that translation can't. Supported TTS languages: Hindi, Bengali, Kannada, Malayalam,
Marathi, Odia, Punjabi, Tamil, Telugu, English, Gujarati (`sarvam.TTS_LANGS`).

**The three tuning levers (from `kannada_voice_tuning.md`), all implemented:**

1. **Prompt (biggest lever):** the regional reply-rule forces **calm, matter-of-fact,
   short** replies (6–12 words, one idea, usually 1 sentence). Short lines collapse the
   TTS pitch swing that otherwise makes it sing-song. It also forces **spoken contracted
   verb forms** (`ಮಾಡ್ತೀನಿ`, not textbook `ಮಾಡುತ್ತೇನೆ`) and **English/technical words kept
   in English** (check, Google, appointment, doctor, report).
2. **TTS config:** `enable_preprocessing=true` (clean rendering of English words, numbers,
   dates) and a **per-language pace** — regional calls at `PHONE_PACE_REGIONAL` (0.95,
   calmer/flatter), English at `PHONE_PACE` (1.1) so it doesn't drag. `pitch` left neutral
   (don't force a voice's pitch — it degrades quality; calmness comes from short sentences
   + speaker choice).
3. **Few-shot phrasing:** ~24 client-provided intent→phrasing exemplars (greeting,
   appointments, doctor status, info, detail collection) are injected into the **Kannada**
   system prompt so the wording matches the client's own style. Examples are romanized for
   reference, but the model is told to reply in **Kannada script** (so Bulbul pronounces
   it). No RAG — the set is small enough to sit in the prompt.

**Speaker choice** (accent/calmness comes from the trained voice, not parameters) is
selected per-lead in the UI; a calm male speaker gets closest to a flat delivery.

---

## 7. Codebase — module by module

| File | Responsibility |
|---|---|
| `app.py` | FastAPI app: routes, startup (DB init + background follow-up poller), the browser demo UI (`INDEX_HTML`), leads UI, agent-config. Runs Uvicorn with `ws_ping_interval=None`. |
| `phone.py` | Twilio Voice webhooks. `voice_answer` returns the `<Connect><Stream>` TwiML (streaming mode) or a `<Say>/<Gather>` fallback. `place_outbound_call` dials a lead. `voice_status` handles missed/completed. |
| `phone_stream.py` | **The real-time engine.** `CallSession` bridges the carrier's media WebSocket to Sarvam STT/TTS + Gemini. Barge-in, backchannels, fillers, memory, marks, per-language pace, Kannada few-shot. |
| `brain.py` | The fast LLM client. `llm_stream()` streams reply deltas from any OpenAI-compatible endpoint (Gemini by default; Groq fallback). Reads `LLM_API_KEY/MODEL/BASE_URL/REASONING_EFFORT`. |
| `sarvam.py` | Sarvam plumbing shared by all modules: `stt()`, `tts()`, `chat()`, `translate()`, model names (`saaras:v3`, `bulbul:v3`), `TTS_LANGS`, `LANG_NAMES`. |
| `notify.py` | The follow-up engine. `send_sms/send_whatsapp/send_email` (each config-gated), `start_sequence` schedules WhatsApp→SMS→Email steps. Drafts messages via Sarvam chat with a template fallback. |
| `store.py` | SQLite storage (stdlib `sqlite3`): leads, messages, sequence_steps, settings. Thread-guarded, short-lived connections. |
| `requirements.txt` | `fastapi, uvicorn, requests, python-multipart, twilio, sarvamai, httpx, websockets` |
| `.claude/launch.json` | **gitignored** — holds live API keys for local dev only. |

---

## 8. Data model

SQLite file at `FOLLOWUP_DB` (default `data.db`; `/data/data.db` on Railway volume).

- **`leads`** `(id, name, phone, email, notes, source, status, created_at)` —
  status ∈ `new|called|missed|contacted|done`.
- **`messages`** `(id, lead_id, channel, direction, body, status, provider_sid, error,
  created_at)` — channel ∈ `whatsapp|sms|email|voice`; status ∈ `sent|failed|not_configured`.
- **`sequence_steps`** `(id, lead_id, seq_type, channel, due_at, status, attempts,
  created_at)` — drives staggered follow-up sending; status ∈ `pending|sent|failed|skipped`.
- **`settings`** `(key, value)` — live-editable agent persona/script (`phone_script`).

---

## 9. API surface

**Browser/UI + control (HTTP, `app.py`):**
- `GET /health` — `{key_loaded, chat_model}`.
- `POST /api/turn` — browser mic demo (STT→chat→TTS one-shot).
- `GET/POST /api/leads`, `GET /api/leads/{id}`, `DELETE /api/leads/{id}`.
- `POST /api/leads/{id}/call` — place an outbound call.
- `POST /api/leads/{id}/followup` — start a WhatsApp/SMS/Email sequence.
- `GET/POST /api/agent-config` — read/write the live persona/script.
- `GET /` — the dashboard UI.

**Telephony webhooks (`phone.py`):**
- `POST /twilio/voice/answer` — returns TwiML (media-stream connect).
- `POST /twilio/voice/turn` — fallback turn-based path (non-streaming mode).
- `POST /twilio/voice/status` — call status callback (missed → follow-up).

**Real-time media (`phone_stream.py`):**
- `WS /twilio/media` — bidirectional μ-law audio + control events.

---

## 10. Configuration — environment variables

| Variable | Purpose | Example / default |
|---|---|---|
| `SARVAM_API_KEY` | Sarvam STT+TTS (+ chat/translate) | `sk_…` |
| `LLM_API_KEY` | Brain LLM key (Gemini) | `AQ.…` |
| `LLM_MODEL` | Brain model | `gemini-2.5-flash` |
| `LLM_BASE_URL` | OpenAI-compatible endpoint | `https://generativelanguage.googleapis.com/v1beta/openai` |
| `LLM_REASONING_EFFORT` | Disable "thinking" for speed | `none` |
| `GROQ_API_KEY` | Fallback brain (if no `LLM_API_KEY`) | `gsk_…` |
| `STREAMING_VOICE` | Enable the low-latency Media Streams path | `1` |
| `PUBLIC_BASE_URL` | Public HTTPS base the carrier can reach | `https://…up.railway.app` |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` | Telephony auth | `AC…` / token |
| `TWILIO_NUMBER` | Caller ID / SMS sender (E.164) | `+1737…` |
| `TWILIO_WHATSAPP_FROM` | WhatsApp sender | `whatsapp:+1415…` |
| `PHONE_LANG` | Default language | `en-IN` |
| `PHONE_SPEAKER` | Default Bulbul speaker | `ritu` / `priya` |
| `PHONE_PACE` | English TTS pace | `1.1` |
| `PHONE_PACE_REGIONAL` | Regional TTS pace (calmer) | `0.95` |
| `BARGE_DELAY` | Barge-in debounce (s) | `0.45` |
| `PHONE_SYSTEM` / `phone_script` (DB) | Agent persona | hospital receptionist |
| `INSTITUTION_NAME` | Used in follow-up copy | `Bright Future Academy` |
| `SEQ_WHATSAPP_MIN/SEQ_SMS_MIN/SEQ_EMAIL_MIN` | Follow-up stagger (minutes) | `0/2/5` |
| `SENDGRID_API_KEY`+`FROM_EMAIL` or `SMTP_HOST/PORT/USER/PASS` | Email channel | — |
| `FOLLOWUP_DB` | SQLite path | `/data/data.db` |
| `FOLLOWUP_POLL_SEC` | Follow-up poller interval | `5` |

---

## 11. When it works / when it fails

**Hard prerequisites for a working call:**
1. App reachable at a **public HTTPS URL** (carrier webhooks + `wss://`). Localhost cannot
   receive carrier webhooks.
2. **All three providers funded:** Sarvam credits (ears+voice), Gemini quota (brain),
   telephony balance. **If Sarvam has zero credits the call connects but the agent can't
   hear or speak** — the single most common failure in testing.
3. On a **trial** telephony account, you can only call **verified** numbers.

**Common failure modes seen & fixed:**
- *Greets then cuts* → almost always the caller hanging up, or the WebSocket closing (a
  server exception). `<Connect><Stream>` keeps the call alive only while the WS is open.
- *"Credits exhausted" instantly* → Sarvam out of credits (swap key / top up).
- *Talking nonsense* → was corrupted conversation memory (fixed: simple coherent memory).
- *Mid-call drops* → carrier keepalive pings (fixed: `ws_ping_interval=None`).
- *Wrong/no language on real calls* → carrier dropped the URL query (fixed: `<Parameter>`).

---

## 12. Deployment (Railway)

- Service: `sarvam-voice`, URL `https://sarvam-voice-production.up.railway.app`.
- Deploy: `railway up --service sarvam-voice --detach`.
- Env: set via `railway variables --service sarvam-voice --set "K=V"`.
  **Important gotcha:** `--skip-deploys` only *stages* a variable; a following `railway up`
  may not restart the container with it — re-set the variable *without* `--skip-deploys`
  (or `railway redeploy`) to actually apply it to the running instance.
- Persistence: a Railway **volume** mounted so `FOLLOWUP_DB=/data/data.db` survives
  redeploys.
- Health check: `GET /health` → `{"key_loaded":true,...}`.

---

## 13. Migrating to Exotel

**Why Exotel:** an Indian carrier gives a real Indian number and lower latency than a US
Twilio number (no trans-Pacific round trip). Exotel's **Voicebot / AgentStream** applet is
a near-clone of Twilio Media Streams: same WebSocket design, same `start / media / stop /
clear / mark` events, base64 audio chunks.

**What actually changes in code (≈1 day of work, contained to `phone.py` + `phone_stream.py`):**
1. **Audio format:** Exotel streams **raw PCM 16-bit** (chunks must be multiples of 320
   bytes) rather than Twilio's μ-law. This *simplifies* our inbound path (no μ-law decode),
   and Bulbul can emit `linear16` for outbound.
2. **Framing/field names:** Exotel's JSON event field names differ slightly from Twilio's —
   remap them in the reader/writer.
3. **Answer applet:** instead of `<Connect><Stream>` TwiML, configure Exotel's Voicebot
   applet to point at the `wss://` endpoint.

**External prerequisites (you, not code):**
- Sign up at `my.exotel.com` and complete **business KYC** (company registration/GST + ID)
  — this is a **multi-day** process, unlike Twilio's instant signup.
- Confirm the **Voicebot / bidirectional streaming** feature is enabled on the account
  (it can be gated; verify before porting so you're not building against a tier you lack).
- Trial: ~₹500–1000 credits, 7–15 days.

**Recommended sequencing:** start Exotel KYC now (the long pole); keep Twilio running
meanwhile; port and A/B latency once the Exotel account + Voicebot are live.

---

## 14. Cost model

> Rates below are **ballpark ranges (INR)** — verify against each provider's live pricing,
> which shifts between plan/model versions. The goal is to show *where the money goes*.

### 14.1 One-time development
Already built (this project). If quoting a client for a from-scratch equivalent:
a real-time streaming voice agent + leads dashboard + follow-up automation is a
**multi-week custom build**. Marginal cost to deploy *this* codebase for a new client:
essentially the setup time (persona/script + numbers + KYC), not new development.

### 14.2 Recurring — per provider

| Component | What you pay for | Approx rate (verify) |
|---|---|---|
| **Exotel number rental** | Monthly rental of the virtual number | ~₹500–1,500 / month by number type |
| **Exotel voice minutes** | Inbound/outbound call minutes | ~₹0.40–0.80 / min |
| **Exotel streaming (AgentStream/Voicebot)** | Bidirectional media streaming add-on | verify — may be a per-minute add-on |
| **Sarvam STT (Saaras)** | Audio transcribed | credits-based, ~₹0.30–0.60 / min-equiv |
| **Sarvam TTS (Bulbul)** | Speech synthesized | credits-based, per-character / min-equiv |
| **Gemini 2.5 Flash (brain)** | Tokens in/out | ~fractions of ₹1 per call (negligible) |
| **Hosting (Railway)** | App server + volume | ~₹400–1,700 / month ($5–20) |

### 14.3 Worked example — one **3-minute** call (order-of-magnitude)

| Line item | Estimate |
|---|---|
| Exotel voice (3 min × ~₹0.60) | ~₹1.8 |
| Exotel streaming add-on (if any, 3 min) | ~₹1.5 (verify) |
| Sarvam STT (~3 min) | ~₹1.2 |
| Sarvam TTS (agent speaks ~1.5 min) | ~₹0.9 |
| Gemini brain (few short turns) | ~₹0.1 |
| **Per-call variable cost** | **~₹5–6** |

Plus **fixed monthly**: number rental (~₹500–1,500) + hosting (~₹400–1,700) +
whatever Sarvam/Exotel plan minimums apply.

**Rule of thumb:** *variable* cost is roughly **₹1.5–2 per minute** of call across all AI +
telephony providers; *fixed* cost is dominated by the number rental + hosting. A pilot
handling, say, 500 calls/month (~3 min each) lands roughly at **fixed (~₹1,500–3,000) +
variable (~₹2,500–3,000) ≈ ₹4,000–6,000 / month** — verify with live rates before quoting.

> Note: WhatsApp business messaging, SMS DLT registration (India), and a verified
> WhatsApp sender/template are **separate external costs/approvals** if the follow-up
> channels go to production.

---

## 15. Security & secrets

- **All API keys live only in Railway env + the gitignored `.claude/launch.json`.** They
  are **never committed** to git. Every diff is scanned for secrets before any push.
- Gitignored: `.claude/`, `data.db`, `*.pdf`.
- Keys pasted into chat during development should be **rotated** afterward (Sarvam `sk_…`,
  Groq `gsk_…`, Gemini `AQ.…`, Twilio auth tokens).
- Twilio/Exotel **account SID** starts with `AC` (Twilio); a `US…` SID is a *User*
  resource, not an account, and cannot authenticate API calls.

---

## 16. Testing & verification

- **Health:** `curl …/health` → `{"key_loaded":true,"chat_model":"sarvam-30b"}`.
- **Provider credits:** cheap live probes — Sarvam TTS (200 = credits OK, 402 = empty),
  Gemini chat completion (200 = quota OK), Twilio `Balance.json`.
- **Style/register without a call:** run `brain.llm_stream` with the built system prompt to
  see Gemini's actual Kannada output (used to verify the calm/short + few-shot tuning).
- **Live-call logs:** `railway logs --service sarvam-voice` (note: it dumps a buffer and
  exits rather than tailing — poll it to capture a call's trace). Look for
  `[stream] start`, absence of `Credits exhausted`, and clean `connection closed`.
- **Logic unit checks:** the commit/barge/mark/backchannel logic is covered by standalone
  async test snippets (idempotent commit, partial-on-barge, stale-mark rejection).

---

## 17. Known limitations & backlog

- **Sarvam credit exhaustion is recurring** — the top operational risk. Move to a paid
  Sarvam plan for production; otherwise calls silently fail when credits run dry.
- **India hosting deferred** — currently Railway (US-ish). Fly.io Mumbai or an Indian host
  would cut latency further; deferred by choice.
- **Exotel port not yet done** — telephony still on Twilio (trial → verified numbers only).
- **Follow-up channels need external approvals** — WhatsApp template + sender, India DLT
  for SMS, SendGrid/SMTP for email.
- **Few-shot exemplars are Kannada-only** — Hindi/Tamil/Telugu use the generic casual rule;
  add per-language exemplars the same way when needed.
- **No RAG / knowledge base** — the agent knows only what's in the persona/script prompt.
  Fine for a receptionist; a large FAQ/knowledge set would need retrieval (and would add
  latency).

---

*Generated as living documentation of the AI Telecaller project. Update alongside code
changes.*
