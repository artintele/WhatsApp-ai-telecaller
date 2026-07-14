# artintele AI Front Office — Development Status & Feature Log

_Branch `claude/trusting-turing-l4wuhe`. **352 unit tests passing**, 18 console pages,
16 Alembic migrations, frontend builds clean._

A chronological record of what's been built and a complete inventory of implemented
features. Companion docs: `USER_MANUAL.md` (how to use it), `APPLICATION_GUIDE.md`
(architecture/API), `VOICE_BRIDGE_CONTRACT.md` (voice integration contract).

---

## 1. Where the product stands

A WhatsApp-first **AI Front Office** that stands in for a Sales + Marketing team and a
receptionist: it captures leads, answers grounded in the business's own knowledge,
qualifies and routes them, books and follows up, runs campaigns, and bridges to a separate
AI **voice** agent — all behind an anti-ban gate so the number stays healthy.

- **Backend:** Python 3.11 / FastAPI (REST + WebSocket).
- **Frontend:** React + Vite + TypeScript console (served same-origin by FastAPI).
- **AI brain:** Google **Gemini** (`gemini-2.5-flash` chat + `gemini-embedding-001`),
  RAG (retrieve → ground → compose). Swappable to OpenAI / Groq / Sarvam by config.
- **Data:** PostgreSQL + pgvector (schema is real; the console runs on an in-memory repo
  in demo/test — see "Persistence scope" in `APPLICATION_GUIDE.md`).
- **Pattern:** MOCK-first — every external dependency sits behind a Protocol with an
  in-memory double, so the whole suite runs offline and deterministically.

---

## 2. Development timeline (by phase)

### Foundation & deploy
- Single-service **Docker** deploy (React SPA served from FastAPI); Railway start fixed
  (Dockerfile `CMD` expands `$PORT`); safe `DATABASE_URL`/`REDIS_URL` defaults so it boots
  in MOCK mode; `/healthz` reports config booleans (login / LLM key / providers — no secrets).

### Phase 1 — quick fixes
- Moved the **AI reply delay** into AI Config; merged Contacts → one **Customers** people DB;
  **CSV file import** on Pipeline.

### Phase 2 — Knowledge Base & Protection
- KB upgrades: **source delete** + **test-retrieval**; inbound **Protection** states
  (rate-limit / spam / bot) surfaced on the console.

### Phase 3 — Smart Triggers (automation engine)
- **When→Then** rules engine (org-scoped, per-action isolation) + builder UI.
  Triggers `new_lead`, `meta_lead`, `stage_changed`, `sequence_ended`; actions
  `start_sequence`, `move_stage`, `stop_sequence`. (`automations` table, migration 0013.)

### Phase 4 — operational outreach builders
- **Templates** create (PENDING approval lifecycle), multi-step **Sequences** builder,
  **Broadcasts** compose.

### Phase 5 — persistence (honest scope)
- `automations` model + migration; documented the in-memory vs DB-backed boundary and
  what needs Postgres+pgvector / Redis+Celery in production.

### Real AI + human-like delivery (earlier groundwork, hardened throughout)
- Real **Gemini** RAG responder (grounded, multilingual incl. Hinglish); provider-key
  detection with MOCK fallback; **WhatsApp-style Playground**; dark-mode contrast fixes.

### CSV import hardening
- Robust parser: auto-detects delimiter, honors quoted fields, maps columns by alias
  (handles **Facebook Lead Ads** exports), normalizes phones, dedupes, live preview.

### Phase 7 — Voice ↔ WhatsApp continuity (5 stages)
1. **Identity & unified timeline** — one contact+conversation per `phone+org`; messages
   carry a `channel` (`whatsapp`|`voice`) so calls and chats share one timeline.
2. **Voice bridge + signed webhook** — provider-agnostic voice client (MOCK) +
   `POST /api/webhooks/voice` (HMAC-verified, idempotent, rate-limited) + the published
   contract.
3. **Voice Smart Triggers** — Whens `call_completed`, `voice_intent`; actions
   `place_call`, `request_callback`; optional `match` filters.
4. **Scenario packs** — opt-in per-vertical playbooks (hospital appointment confirm +
   T-24h/T-2h reminders, sales demo→call→recap, education enquiry→call→brochure, generic
   support→callback, existing-customer upsell, outbound call) + appointment-anchored
   reminders.
5. **CSV → call path** — imported leads fire `new_lead`, optionally auto-call + nurture
   (deduped/normalized).

### Multi-sector agent training
- **Role modes** (receptionist / sales / marketing / owner) + **lead-state** (cold / hot /
  existing) shape the master system prompt.
- **Sector packs** for 11 verticals + generic (keywords, qualification questions, CTA,
  default role) — applied with one click; sector hot-terms boost buy-intent.
- **Opening lines**: channel variants + per-sector greetings, used as the agent's first turn.

### Conversational quality fixes (most recent)
- **Memory:** the responder now receives full conversation **history** — it greets once,
  remembers the name, follows a booking flow, and never re-greets (was stateless before).
- **Hard grounding:** never states fees/availability/doctors/slots unless in the KB —
  defers to a human instead of inventing numbers.
- **Receptionist booking flow:** collects name → age → new/returning → department →
  date/time → contact, with a safety line (ER) for symptoms/urgency.
- **Inbox "Simulate incoming":** now produces an AI reply (varied messages); hot/angry
  messages correctly escalate to a human instead of auto-replying.
- **Graceful provider hiccups:** a transient Gemini 503/overload shows a human "try again"
  line (not a raw error); LLM client retries 4×.
- **Realistic typing:** Playground typing time scales with reply length (snappy for short,
  longer for long) instead of a flat delay.
- **Profile-update bug fixed** (partial PUT no longer wipes other fields) + test suite
  hardened against shared-state leaks (autouse isolation fixture).

---

## 3. Feature inventory (what's implemented)

### Console (18 pages)
Inbox (live 3-pane, AI toggle, takeover/handback, multi-type composer, stage/assign,
simulate), Dashboard, Pipeline (CRM board + CSV import), Customers, AI Config 🔒
(agent mode, sector packs, openers, qualification, reply delay, live Playground),
Onboarding (KB ingest text/URL/PDF/image + delete + test retrieval), Playground,
Triggers 🔒 (scenario packs + When→Then builder), Protection, Sequences, Broadcasts,
Templates (create 🔒), Deliverability, Analytics, Tools 🔒 (Neural Engine modules),
Buy-intent 🔒, Team 🔒. (🔒 = admin-only.)

### The AI brain
RAG over the org KB; role-mode + lead-state aware master prompt; conversation memory;
multilingual; disclosed-AI; grounded with citations; escalates on frustration / distress /
hot buy-intent; humanized delivery.

### Automation
Smart Triggers (7 Whens, 5 actions, match filters); scenario packs per vertical;
Sequences with appointment-anchored reminders; buy-intent scoring with per-org threshold +
sector boost.

### Voice continuity
Signed inbound webhook, provider-agnostic outbound voice client (MOCK), shared timeline,
voice triggers/actions, per-vertical packs. The voice repo connects via one decoupled,
contracted bridge.

### Safety & deliverability
Outbound anti-ban gate (consent + 24h window + pacing + per-number caps); inbound
protection (rate-limit / spam / bot); template approval lifecycle; number warm-up + circuit
breaker; broadcast auto-pause on block-rate spikes.

### Platform
PBKDF2 auth, RBAC (owner/admin/agent), CSRF double-submit, org-scoping everywhere;
WebSocket live updates; config-driven provider selection; Docker/Railway deploy.

---

## 4. Quality bar
- **352 unit tests** pass; offline & deterministic (MOCK-first).
- Frontend type-checks and builds; single Alembic head (0016).
- Commits are SSH-signed; one logical change per commit; tests added per change.

---

## 5. Known integration seams (honest scope)
- **DB-backed repos / pgvector / Redis+Celery** are the production target; the console runs
  on in-memory stores in demo/test (env-switch + `alembic upgrade head` swaps them in).
- **`whatsapp_intent`** is dispatched from the inbound route on the shared repo; the
  production webhook `InboundProcessor` uses a separate repo, so unifying them is the
  remaining wiring.
- **Voice agent** is a separate repo; it implements the other half of the bridge contract
  and is enabled with `VOICE_PROVIDER=http`.
- Some **Neural Engine modules** (e.g. Bump Message) are configurable flags whose scheduled
  execution runs on the production worker stack.
- Live behaviour needs real keys: set `LLM_PROVIDER=gemini` + `GEMINI_API_KEY` (and BSP
  creds) so the agent is human-like and grounded; in MOCK mode replies are deterministic.

_See `git log` on the branch for the full commit-level history._
