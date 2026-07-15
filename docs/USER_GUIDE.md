# Artintele AI Front Office — Operator's Guide

How the platform works end to end and how to run it day to day. The page-by-page
console reference is [`whatsapp-agent/docs/USER_MANUAL.md`](../whatsapp-agent/docs/USER_MANUAL.md);
the multi-tenant rollout design is [`ADMIN_CONTROL_PLANE.md`](ADMIN_CONTROL_PLANE.md).

## 1. The two halves of the platform

One product, two front doors. Customers reach you on **WhatsApp** (the chat agent)
and on the **phone** (the AI telecaller, "Priya"). Both are driven by the *same AI
configuration* and hand work to each other over a signed bridge:

- **WhatsApp Agent** — operator console: Inbox, Pipeline (CRM), AI Config,
  Knowledge Base, Smart Triggers, Sequences, Broadcasts, Analytics, Team.
  Everything behind an anti-ban gate on the official Cloud API.
- **AI Telecaller** — places and answers real calls via Twilio. Greets in English,
  switches to Hindi the moment the caller does. Confirms the caller's name and
  never guesses "sir/ma'am".
- **The bridge** — chat can trigger a call (`place_call` / `request_callback`) with
  the conversation's purpose + summary attached; the call's outcome
  (`call.completed`, HMAC-signed) flows back and can fire WhatsApp follow-ups.

## 2. The golden sequence — a lead's journey

1. Customer messages on WhatsApp ("What are your OPD timings?").
2. The chat AI answers from the Knowledge Base, in the sector persona.
3. Buy-intent scoring marks the lead HOT as signals accumulate.
4. A Smart Trigger places a call, sending purpose + chat summary along.
5. Priya calls — English/Hindi, already knowing the context — and books an appointment.
6. `call.completed {appointment_booked}` hits the webhook (idempotent, signed).
7. A trigger starts the confirmation sequence: WhatsApp confirmation + T-24h/T-2h reminders.

Guarantees: consent + the 24-hour window + anti-ban gate on every outbound
message; idempotent request/event ids so retries never double-book; per-call
context isolation so concurrent calls never mix.

## 3. First-day setup (in order)

1. **Sign in** (seeded owner login from `OPERATOR_USERNAME`/`OPERATOR_PASSWORD`).
2. **Name the business** — AI Config → business name & details. The AI quotes this
   constantly; a stale name here makes the agent talk like the wrong business.
3. **Apply a sector pack** — AI Config → Sector pack (e.g. Hospitals & clinics).
   Sets agent mode, CTA, qualification questions, hot-lead signals — and rewrites
   the telecaller's phone persona automatically.
4. **Feed the Knowledge Base** — Onboarding → text/URLs/PDFs. Sector pack =
   behavior; KB = facts (doctors, timings, fees). The AI only states facts found here.
5. **Test in the Playground** — chat as a fake customer; nothing reaches real customers.
6. **Enable a scenario pack** — Triggers → Scenario packs (e.g. hospital): installs
   confirm-call, reminder and follow-up automations in one click.
7. **Check the telecaller** — Telecaller page: green status, mic demo. Real calls
   need Twilio credentials + a public URL.
8. **Invite your team** — Team page. Agents see Inbox/Pipeline; admin pages stay hidden.

## 4. Daily operations, by role

- **Agent**: work the Inbox (take over from the AI, hand back), move Pipeline
  stages, watch live call transcripts, act on "callback requested" leads.
- **Admin/owner**: tune AI Config + KB (every save syncs to both agents), run
  Broadcasts/Sequences, watch Analytics and Protection/Deliverability.

## 5. The AI Telecaller page

Status strip (Sarvam/Gemini/Twilio), browser mic demo, live per-call transcript
(language switches + caller-name detection shown live), place a test call.

> **Persona is managed, not hand-edited.** Any save in AI Config overwrites the
> persona box on this page. AI Config is the steering wheel; the persona box is
> for quick experiments only.

## 6. What stays in sync automatically

| You change… | …and this follows |
|---|---|
| Business name / details / hours | Chat grounding **and** the telecaller's spoken facts |
| Agent mode | Both agents' goals and tone |
| Sector pack | Mode + CTA + questions + hot signals + phone persona |
| Qualification questions | Woven into chat and phone conversations |
| Scenario pack / Smart Triggers | Cross-channel automations (chat → call → chat) |
| Call outcome | Pipeline stage, sequences, reminders |

Sync is best-effort: if the telecaller is down the profile save still succeeds and
returns `voice_synced: false`.

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| "Application error" on calls | Tunnel died — restart it, update `PUBLIC_URL` + the Twilio number's voice webhook |
| AI talks about the wrong business | Fix business name/details (AI Config) and KB (Onboarding) |
| Phone persona didn't update | Check `voice_synced`; telecaller running? `VOICE_AGENT_BASE_URL` right? |
| Stuck in the wrong call language | Say "English please" / "हिंदी में बोलिए" — explicit requests always win |
| Canned chat replies | `LLM_PROVIDER=mock` — set a real provider + key |
| WhatsApp doesn't actually send | `BSP_PROVIDER=mock` — needs Meta Cloud API credentials |
