# artintele — AI Front Office (WhatsApp Sales Agent)

_Complete feature & workflow reference. Last updated: 2026-06-28._

This is the single source of truth for **what the application does**, **how each
feature works**, and **the end-to-end workflows** a business runs on it. It
reflects the code on branch `claude/trusting-turing-l4wuhe`.

---

## 1. What this is

An **AI Front Office** delivered over WhatsApp: one always-on agent that does the
job of a Sales + Marketing team and a receptionist. It captures leads, answers
questions grounded in *your* business knowledge, qualifies and routes them, books
demos, follows up automatically, runs broadcast campaigns, and hands off to a
human the moment it matters — all while staying inside WhatsApp's policy limits so
the number doesn't get banned.

**Built only on the official WhatsApp Business Platform (Cloud API)** through a
verified BSP (Business Solution Provider). No unofficial libraries — those puppet
a personal account, violate WhatsApp's terms, and cause most bans.

> **AI voice calling is intentionally out of scope here** — it's a separate agent.
> This product is the WhatsApp/text front office.

### How it replaces roles
| Role | What the agent does |
|---|---|
| **Receptionist** | Greets every inbound 24/7, answers FAQs, captures details, books appointments. |
| **Sales rep** | Qualifies leads with your questions, recommends, handles objections, escalates hot/high-value leads to a human. |
| **Marketing** | Segmented broadcast campaigns, drip follow-up sequences, template management, deliverability monitoring. |

---

## 2. Architecture at a glance

| Layer | Choice |
|---|---|
| Backend | **Python 3.11 / FastAPI** (REST + WebSocket) |
| Frontend | **React + Vite + TypeScript** operator console (served same-origin by FastAPI) |
| Database + vectors | **PostgreSQL + pgvector** (relational data *and* the RAG knowledge base) |
| Jobs / scheduling | **Celery + Redis** (reminders, sequence steps, quality polling) |
| AI | **Google Gemini** — `gemini-2.5-flash` (chat) + `gemini-embedding-001` (embeddings), via the OpenAI-compatible endpoint |
| Channel | **WhatsApp Cloud API** via BSP (`360dialog` or `meta_cloud`) |

### Two design principles that matter

1. **MOCK-first.** Every external dependency (LLM, BSP, DB, Redis) sits behind an
   interface with an in-memory mock. Selecting the real implementation is a config
   (env-var) switch. This is why the app runs and demos fully offline, and why
   tests are deterministic.
2. **RAG, not fine-tuning.** The AI is *not* retrained on your data. Your
   knowledge is ingested → embedded → retrieved at question time → the LLM composes
   a grounded answer. You update knowledge by editing sources, not by retraining —
   changes take effect immediately. (See §6.)

---

## 3. Roles & access (RBAC)

Three roles, enforced server-side and reflected in the console nav:

| Role | Can do |
|---|---|
| **owner** | Everything. The seeded login is the org owner. |
| **admin** | Everything except destructive org-level actions; can manage team, triggers, broadcasts, templates, tuning. |
| **agent** | Operate the Inbox/Pipeline, reply to leads, move stages — but **not** admin mutations (team, triggers, broadcasts, numbers, tuning). |

Security: PBKDF2-hashed passwords, short-lived session cookies, and CSRF
double-submit protection on all cookie-authenticated mutations. Everything is
**org-scoped** — data from one tenant is never visible to another.

---

## 4. The operator console (every page)

Navigation order matches the sidebar. Admin-only pages are marked 🔒.

### Inbox
The live conversation cockpit (3-pane: list · thread · context).
- See every WhatsApp conversation in real time (WebSocket-driven).
- **AI Auto-Reply toggle** per conversation — leave the AI on autopilot, or switch
  it off so a human takes over.
- **Takeover / Hand-back** — a human can seamlessly take a thread and later return
  it to the AI.
- Multi-type composer: text, media, **payment link**, location share — all routed
  through the outbound anti-ban gate.
- Live typing/presence indicators; per-message emotion & intent tags.
- Move a conversation along the pipeline **stage** inline.

### Dashboard
Operational intelligence: totals, conversion/qualification rates, pipeline stage
breakdown (donut + bar charts), scoped by vertical.

### Pipeline (CRM)
A kanban board of leads by stage: **new lead → contacted → demo scheduled →
closed won / closed lost / ignored**.
- Move a lead's stage or assign it to a rep from the card.
- **Add a lead** manually (name + phone).
- **Import leads** in bulk — see §9. Robust CSV import.

### Customers
The people database: every contact with vertical, **consent status** (opted-in /
opted-out), last emotion, last intent. Search by name or phone.

### AI Config 🔒
The "train your AI" hub (KB + live test, side by side).
- **Business information**: org name, what you do, tone/greeting, policies.
- **Qualification questions**: the questions the AI weaves in to qualify a lead
  (budget, timeline, company size…).
- **AI reply delay**: Instant / 3s / 5s — a human-like pause before auto-replies.
- Right pane is the **WhatsApp-style Playground** to test instantly.

### Onboarding
Feed the knowledge base. Ingest sources and they're immediately searchable:
- Paste **text**, add a **URL** (fetched & ingested), upload a **PDF** or an
  **image** (multimodal). Each becomes embedded KB chunks.
- **Remove** a source; **Test retrieval** box to see what the AI would pull for a
  given question.

### Playground
Full-screen **WhatsApp-style sandbox chat** with your agent — grounded in your KB,
with a header (avatar, online/typing status), green/white bubbles, timestamps,
delivery ticks, and a `grounded`/`ungrounded` badge + citations on each AI reply.
**Nothing here is ever sent to a customer.**

### Triggers (Smart Triggers) 🔒
The **When → Then** automation builder. Pick an event, pick an action; rules fire
automatically as leads move. (See §5.)

### Protection
The inbound defense dashboard: rate-limit / spam / bot events, blocked counts,
all-clear state. (See §8.)

### Sequences
Multi-step **drip** follow-up flows. Build a sequence as a list of timed steps
(N hours after enrollment + message text), choose a vertical, and watch per-contact
enrollment state (active / completed / paused / cancelled). Stop an enrollment any
time.

### Broadcasts
Segmented **template campaigns**: compose with an approved template + vertical,
set a send rate, and monitor live **block rate** and **conversion** — with
**auto-pause on block spikes** to protect the number.

### Templates
WhatsApp message templates with **approval status**, quality rating, and block
rate. 🔒 **Create** a template (name / language / category / body with `{{1}}`
variables) — it enters **PENDING** until WhatsApp approves it.

### Deliverability
Per-number health: quality rating, messaging-limit tier, warm-up state, circuit
breaker (auto-pause a cooling number). The reputation guardrails that keep volume
flowing.

### Analytics
Deeper reporting: pipeline funnel, protection analytics, outcome metrics.

### Tools (Neural Engine) 🔒
Toggle the automation modules that power the CRM: Auto Follow-Up, Bulk Message,
Bump Message, Email Connect, Lead Data extraction, Sales Agent, Scheduling Agent,
Neural Customizer (bespoke logic request). Per-module enable + settings.

### Buy intent 🔒
Tune the **buy-intent threshold** per org and live-score sample messages. When an
inbound crosses the threshold, the hot lead is escalated to a human.

### Team 🔒
Manage console accounts + sales reps: invite, set role, availability, working
hours, timezone, capacity (max open leads), and weight — all of which feed lead
rotation.

---

## 5. Smart Triggers — the automation engine

A **When → Then** rules engine that runs the playbook with no human in the loop.

**Triggers (When):**
- `new_lead` — a lead is created (manual, import, or inbound)
- `meta_lead` — a lead arrives from a Meta (Facebook/Instagram) Lead Ad
- `stage_changed` — a lead moves to a pipeline stage
- `sequence_ended` — a follow-up sequence finishes

**Actions (Then):**
- `start_sequence` — enroll the contact in a drip sequence
- `move_stage` — move the lead to a stage
- `stop_sequence` — cancel the contact's active sequences

Rules are **org-scoped**, can be enabled/disabled, and each action is isolated:
if an action fails, it **never breaks** the event that triggered it. A seeded demo
rule ships: *"When a new lead is created → start the incomplete-form nudge
sequence."*

Production schema: the `automations` table (Alembic migrations `0013`–`0016`). The
console currently runs the engine on an in-memory store with the same surface (see §11).

### Voice ↔ WhatsApp continuity (Phase 7)
A separate **AI voice-agent repo** (Twilio + Gemini + Sarvam) integrates through one
decoupled, signed bridge — neither repo imports the other. See
`docs/VOICE_BRIDGE_CONTRACT.md`.
- **Shared timeline:** one contact + conversation per `phone+org`; messages carry a
  `channel` (`whatsapp` | `voice`) so a call summary and chat sit on one thread.
- **Inbound (Voice → WA):** signed webhook `POST /api/webhooks/voice` (HMAC-verified,
  idempotent on `event_id`, rate-limited) accepts `call.completed` / `callback_requested`,
  records the call on the timeline, and fires Smart Triggers.
- **Outbound (WA → Voice):** the `place_call` / `request_callback` actions reach the
  voice repo via a provider-agnostic client (MOCK until the repo is wired).
- **New triggers/actions:** Whens `call_completed`, `voice_intent`, `whatsapp_intent`;
  Thens `place_call`, `request_callback`. Rules can carry a `match` filter (e.g. only
  fire on `disposition=appointment_booked`).
- **Scenario packs** (opt-in, per vertical): **hospital** (booked call → WhatsApp
  confirmation + T-24h/T-2h reminders anchored to the appointment time), **sales**
  (demo intent → call → WhatsApp recap), **education** (enquiry → call → brochure),
  **generic** (talk-to-support → callback), **outbound** (every imported/added lead →
  call → nurture). Enable from the Triggers page.

---

## 6. The AI brain (RAG pipeline)

How a reply is produced, end to end:

1. **Ingest** — sources (text/URL/PDF/image) are chunked and **embedded**
   (`gemini-embedding-001`, 3072-dim) into the KB (pgvector in prod).
2. **Classify** — each inbound message is classified for **emotion** and
   **intent**, and scored for **buy-intent**.
3. **Escalate or answer**:
   - Frustration / high buy-intent → **hand off to a human** (disclosed-AI: when
     the human replies, the handoff is transparent).
   - Otherwise → **retrieve** the most relevant KB chunks and have the LLM compose
     a **grounded** answer in the lead's language.
4. **Humanize delivery** — a length-scaled "typing…" delay so it reads like a
   person, not an instant bot. Configurable (Instant / 3s / 5s).
5. **Qualify** — the agent weaves in your qualification questions naturally.
6. **Safety** — on any LLM failure it falls back to a human handoff rather than
   guessing.

**Grounding guarantee:** answers cite the KB chunks they used; if nothing relevant
is found the reply is marked `ungrounded` so you can see the gap and add a source.

**Multilingual:** detects the lead's language (incl. Indic languages + Hinglish)
and replies in kind.

**Role mode & lead-state.** The agent runs in one of four modes — **receptionist**
(route + book), **sales** (qualify + close), **marketing** (offer-led), **owner**
(decision-level reassurance) — set per org in AI Config. Every reply also adapts to
the **lead state**: *cold* (educate, one qualifying question, low-friction next step),
*hot* (confirm specifics, concrete CTA now — detected via the buy-intent score), or
*existing* (skip basics, focus on renewal/upsell — on the live path where the contact
is known).

**Sector packs.** AI Config offers one-click starter packs for 11 verticals (schools,
training, hospitals/clinics, wellness, real estate, construction, hardware suppliers,
travel, IT services, restaurants/hotels, resorts) plus a generic fallback. Applying a
pack seeds the agent mode, qualification questions, keywords, and a default
call-to-action; the KB + catalog still supply the actual domain facts, so the same
agent serves any sector.

---

## 7. Lead capture, qualification & routing

- **Channels in:** WhatsApp inbound, manual add, bulk CSV import, **Meta Lead Ads**
  webhook (signature-verified, rate-limited).
- **Qualification:** driven by the questions you set in AI Config.
- **Buy-intent routing:** a crossing escalates the hot lead to a human.
- **Rotation:** leads are assigned to reps by availability, working hours,
  timezone, capacity (max open leads), and weight.

---

## 8. Staying un-banned (the two gates)

**Outbound — anti-ban gate.** Every outbound message passes a gate that enforces
consent, the 24-hour customer-care **window**, pacing/rate limits, and per-number
send caps. Broadcasts auto-pause on block-rate spikes; cooling numbers trip a
circuit breaker.

**Inbound — protection layer.** Cross-cutting middleware on public endpoints:
rate-limiting, spam/bot detection, and block/allow lists. Events surface on the
Protection page.

---

## 9. Robust CSV lead import

The Pipeline importer accepts **real-world exports**, not just a tidy
`name,phone` file:
- **Auto-detects the delimiter** (comma / tab / semicolon / pipe).
- **Honors quoted fields** that contain commas (e.g. `"New Leads, ad set"`).
- **Detects the header and maps columns by alias** — `full_name`, `phone_number`,
  `mobile`, `first_name`+`last_name`, etc. → so a **Facebook Lead Ads export**
  (~16 columns) imports correctly, mapping `full_name`→name and
  `phone_number`→phone.
- **Infers the phone column by shape** when there's no header.
- **Normalizes phone numbers** (`+91 79933 36144` → `+917993336144`).
- **Skips rows without a usable phone** and reports the count.

The import card shows a **live preview** ("Detected N leads · M skipped") before
you commit, and a banner after ("Imported N · skipped M").

---

## 10. Data model (21 tables)

`contacts`, `conversations`, `messages`, `consent_events` (append-only),
`templates`, `numbers`, `quality_events`, `sequences` / `sequence_enrollments`,
`broadcasts`, `kb_chunk` (pgvector), `products`, `sales_inquiries`,
`outcome_events` (billable outcomes), `team_members`, `lead_assignments`,
`org_pages`, `billing_plans`, `protection_events`, `business_profiles`, and
`automations` (Smart Triggers). 13 Alembic migrations; every row is org-scoped.

---

## 11. Persistence scope (honest boundary)

The full relational schema is real and migration-managed. What runs in tests/demo
vs. what needs real infrastructure:

| Surface | In tests / demo | Production (`REPO_BACKEND=db`) |
|---|---|---|
| Console API (conversations, leads, pipeline, sequences, templates, broadcasts, triggers) | in-memory repository (deterministic, offline) | **Built**: `DbOperatorRepository` (app/api/db_repo.py) over the migrated schema |
| RAG knowledge base | in-memory embedder/store (`LLM_PROVIDER=mock`) | Postgres + pgvector, real Gemini embeddings |
| Sequencer / broadcaster fan-out | synchronous, single-process | Celery + Redis workers |
| Smart Triggers store | in-memory (seeded) | **Built**: `DbAutomationStore` over the `automations` table |
| Team / AI config / tools / buy-intent tuning | in-memory dicts | **Built**: `prod_stores.py` over `team_members` / `business_profiles` |
| Sessions / CSRF | in-process | Redis-backed |

Because every external dep is behind an interface, flipping the env vars
(`LLM_PROVIDER`, `BSP_PROVIDER`, `DATABASE_URL`, `REDIS_URL`) + running migrations
swaps in the persistent path **without changing the API or UI** — it's a wiring
change, not a rewrite.

---

## 12. API surface (grouped)

All under `/api`, session-authenticated; mutations require the CSRF header.

- **auth**: `login`, `logout`, `me`
- **conversations**: list/detail, `reply`, `ai` toggle, `takeover`, `handback`,
  `stage`, `assign`, `typing`
- **leads**: create, `import`
- **contacts / customers**: list, detail
- **sequences**: list/detail, create, enrollments, stop
- **broadcasts**: list, create, pause
- **templates**: list/detail, create
- **automations** (Smart Triggers): list, `meta`, create, toggle, delete
- **knowledge**: `fetch` (retrieval test)
- **onboarding**: profile get/save, sources list/ingest(text|url|pdf|image)/delete
- **playground**: `chat`
- **buy-intent**: config get/save, score
- **team**: members CRUD
- **numbers / channels / rotation / billing / analytics / tools**
- **webhooks** (public): WhatsApp inbound, **Meta Lead Ads** (signature-verified)
- **ws**: WebSocket for live updates
- **healthz**: config booleans (no secrets) — confirm which env the deploy picked up

---

## 13. Deployment

Single-service Docker (multi-stage: build the React app → serve via FastAPI). The
SPA is served same-origin so cookies / CSRF / WebSocket all work. Deployed on
**Railway** (no `startCommand`; the Dockerfile `CMD` expands `$PORT`).

**Required env vars (production):** `SECRET_KEY`, `OPERATOR_USERNAME`,
`OPERATOR_PASSWORD`, `DATABASE_URL`, `REDIS_URL`, `BSP_PROVIDER`,
`LLM_PROVIDER=gemini` + `GEMINI_API_KEY`, and BSP credentials. **Secrets live only
in env vars** — never in code; `.env` is git-ignored.

`/healthz` returns booleans (`operator_login_configured`, `llm_key_configured`,
`bsp_provider`, `llm_provider`) so you can confirm the running deploy's config
without exposing secrets.

---

## 14. End-to-end workflows

**A. New inbound lead (fully automated)**
1. A WhatsApp message arrives → protection layer checks it → contact + conversation
   created → `new_lead` trigger fires.
2. The Smart Trigger enrolls the contact in the onboarding/nudge sequence.
3. The AI classifies emotion/intent, retrieves KB context, and replies (grounded,
   in the lead's language, after a human-like pause), weaving in qualification
   questions.
4. If buy-intent crosses the threshold or frustration is detected → escalate to a
   human; the assigned rep (by rotation) takes over from the Inbox.
5. Stage moves to `contacted` → any `stage_changed` triggers fire.

**B. Meta Lead Ad → demo booked**
1. Lead Ad submission hits the Meta webhook (signature-verified) → `meta_lead`
   trigger → contact created + sequence started.
2. The agent reaches out, qualifies, and (with the Scheduling tool) proposes slots
   and confirms a demo → stage `demo_scheduled`.

**C. Bulk import + broadcast**
1. Upload a Facebook Lead Ads CSV on Pipeline → robust parser maps columns →
   preview → import (bad rows skipped).
2. Create/approve a template → compose a segmented Broadcast → send at a safe rate
   → monitor block/conversion; it auto-pauses if blocks spike.

**D. Train & test the AI**
1. AI Config: describe the business + qualification questions; Onboarding: add KB
   sources (PDF/URL/text/image).
2. Playground: chat as a lead would; confirm answers are `grounded` with citations;
   add sources where you see `ungrounded`. Changes take effect immediately (RAG).

---

## 15. Out of scope (by design)

- **AI voice calling** — a separate agent/product.
- Human-impersonation — the AI is **disclosed**; handoff to a human is a feature.
- Unofficial WhatsApp libraries — official Cloud API only.

---

_For build history, architecture rationale, and the production runbook, see
`docs/PROJECT_STATUS.md`. For the local run/verify recipe, see
`.claude/skills/run-app`._
