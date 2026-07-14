# WhatsApp AI Sales Agent — Project Status & Recommendations

_Baseline tag **v0.2.0** (commit `a430fdd`, 141 tests). Updated through the
strategic build-out **Stage 0 + Wedge A + Wedge B** — **188 unit tests passing**._

This document records what has been built, how it's structured, what is deliberately
left as an integration seam, and the recommendations (technical, product/logical,
ops, security/compliance) for taking it to production.

### Strategic positioning (the why behind Stages 0–2)
We do **not** compete on per-minute price or on human-impersonation. The edge is:
- **Wedge A — sell deliverability + outcomes, not minutes/messages.** Attribution,
  per-number SLA reporting, and pluggable outcome-based pricing.
- **Wedge B — channel-adaptive orchestration.** One brain (RAG + emotion + reputation
  + consent) picks WhatsApp / SMS / voice per moment, with graceful fallback when a
  number is cooling. Disclosed-AI with human handoff is a **feature**, not a weakness.
- Numbers are always **dedicated to one org** (never a shared warm pool).

---

## 1. What this is

A WhatsApp-first AI sales agent on the **official WhatsApp Business Platform (Cloud
API via the 360dialog BSP)** — bilingual→multilingual, emotion-aware, grounded RAG,
with scheduling, follow-up sequences, broadcasting, an outbound **anti-ban gate**,
inbound **protection**, an operator console (REST + WebSocket + React), lead
ingestion/rotation, and a public org page. Stack: **Python 3.11+/FastAPI,
PostgreSQL+pgvector, Celery+Redis, Sarvam (Indic) + OpenAI, React/Vite/TS**.

Built in phases; every feature ships with tests and was committed incrementally.

---

## 2. What has been built (by area)

### Data layer (`app/db/`)
- SQLAlchemy 2.0 models (18): `contacts` (+`org_id`), `consent_events` (append-only,
  DB trigger), `conversations` (24h `window_expires_at`, +`org_id`), `messages`,
  `templates`, `numbers`, `quality_events`, `sequences`/`sequence_enrollments`,
  `broadcasts`, `kb_chunk` (pgvector + `org_id`), `products`, `sales_inquiries`,
  `team_members`, `lead_assignments`, `protection_events`, `org_pages`,
  `outcome_events` (Wedge A), `billing_plans` (Wedge A).
- Alembic baseline + incremental migrations (`0001`–`0009`); deterministic constraint
  naming; `vector` extension + HNSW cosine index; consent append-only enforced by a
  Postgres trigger. `0007` adds `org_id` to contacts/conversations (backfilled from
  `attributes`); `0008` `outcome_events`; `0009` `billing_plans`.

### BSP transport (`app/bsp/`)
- Provider-agnostic `BSP` interface; **360dialog** Cloud-API impl (httpx, `D360-API-KEY`,
  tenacity retries); **MOCK** provider. Quality rating + messaging tier read from the
  documented endpoints. Factory selects by `settings.bsp_provider`.

### Consent + 24h window (`app/services/`, `app/utils/time_windows.py`)
- Append-only consent ledger + denormalized contactability cache; instant STOP.
- 24h customer-service window math; outbound decision = free-form vs template.

### Outbound anti-ban gate (`app/antiban/`)
- Single gauntlet: **consent → window → quality → pacing → template → send**.
- Real quality circuit breaker (poll + delivered/read/blocked/reported feedback),
  number **warm-up state machine** (50→250→1k→tier climb), pacing with send-window
  + per-contact/per-number caps + multi-number rotation.

### RAG agent (`app/rag/`)
- One shared **`knowledge_fetch`** (org-scoped, citations, strict isolation) used by
  every retrieval path. Grounded compose (no context → fallback, model never invents).
- **Multilingual**: 11 Indic languages + English + Hinglish, code-switch detection,
  per-org active-language policy, product-term glossary, dual-model router (Sarvam).
- Emotion/intent classifier + tone conditioning + escalation (frustrated / distress /
  high-value → human handoff). Guardrails (PII masking, unsafe screen).

### Scheduling, sequencer, broadcaster (`app/scheduling/`, `app/sequencer/`, `app/broadcaster/`)
- Calendar providers: Google + **LMS/HMIS** (REST) + MOCK; `provider_for_vertical`.
- Booking agent + T-24h/T-2h reminders (utility templates via the gate, Celery).
- Event-driven sequencer (window-aware, stop-on-reply, frequency cap).
- Broadcaster: segment + paced template sends, multi-number rotation, **auto-pause on
  block-rate spike**, SMS/voice fallback, analytics, quality alerts.

### Sales + lead lifecycle (`app/sales/`, `app/integrations/`)
- AI sales agent: catalog-grounded pitch + tunable buy-intent → logs Sales Inquiry +
  emits `lead.intent`.
- **Meta Lead Ads** ingestion (signature-verified webhook, field mapping, DPDP consent,
  de-dupe, `lead.created`).
- **Lead rotation**: round-robin / weighted / skill, availability + working hours,
  fallback queue, idempotent + append-only audit; `lead.created` consumer.

### Inbound protection (`app/protection/`)
- Cross-cutting middleware on public endpoints: per-IP + per-identifier rate limiting
  (Redis/in-memory), spam/abuse heuristics, bot defense (timestamp/honeypot/signature),
  allow/block lists, `protection_event` records + analytics rollup.

### Operator console (`app/api/`, `web/`)
- Session-auth (HMAC over `SECRET_KEY`), REST + WebSocket, org-scoped reads, mutations
  (takeover/reply, pause/resume number, pause broadcast, stop enrollment, assign/
  reassign, knowledge fetch, org-page editor).
- React/Vite/TS dashboard: Inbox (live), Deliverability, Broadcasts, Sequences,
  Templates, Analytics, Contacts — artintele palette.
- Public org display page (`/p/{slug}`): injection-safe markdown renderer, cached,
  rate-limited.

---

## 2A. Strategic stages (post-v0.2.0)

Three stages built on top of the phased work, one stage per turn, each fully tested.

### Stage 0 — Production prerequisites
- **`org_id` is now first-class on `contacts` + `conversations`** (migration `0007`,
  backfilled from `attributes`), with indexes. Meta ingestion sets the column.
- **Org scoping enforced across the operator API**: every read/mutation in
  `app/api/mock_data.py` takes `org_id` and filters/validates it (`_org_ok`); all
  route handlers thread `operator.org_id`. Cross-org reads are blocked (tested).
- **WhatsApp webhook wired end-to-end** (`app/api/routes/webhooks.py` +
  `app/services/inbound.py`): GET handshake + signature-verified POST → resolve org →
  upsert contact/conversation → register inbound (24h window) → protection → STOP →
  first-inbound service opt-in → reply engine → **anti-ban gate** → persist; status
  callbacks → `quality_watch.ingest_signal`. Behind `InboundProcessor` with an
  in-memory repo + `MockReplyEngine` double.
- **`lead.created` → rotation composed** into Meta ingestion via `CompositeEventSink`
  + `LeadCreatedHandler` (record AND auto-assign).
- **Redis rate limiting + DB protection sink** selectable by env
  (`PROTECTION_USE_REDIS`, `PROTECTION_PERSIST_EVENTS` → `DbProtectionEventSink`).
- **Structured logging + trace IDs** (`app/core/logging.py`): `configure_logging`,
  `get_logger`, `RequestIdMiddleware` (binds a `trace_id` contextvar, echoes
  `X-Request-ID`).

### Stage 1 — Wedge A: outcomes, deliverability, metering
- **Outcome attribution** (`app/billing/outcomes.py`, model `outcome_events`,
  migration `0008`): `OutcomeRecorder` (org-scoped, idempotent) + `OutcomeEventHandler`
  mapping domain events → billable outcomes (`lead.intent`→qualified_lead,
  `lead.converted`→conversion, `demo.booked`→booked_demo, `payment.recovered`→
  recovered_payment). `GET /api/analytics/outcomes`.
- **Deliverability SLA reporter** (`app/analytics/deliverability.py`): per-number
  `delivery_rate / read_rate / answer_rate / block_rate / report_rate` from raw
  counters; org-scoped `DeliverabilityReporter`. `GET /api/analytics/deliverability`.
- **Pluggable metering** (`app/billing/metering.py`, model `billing_plans`, migration
  `0009`): `OutcomeBasedPlan` + `PerConversationPlan` behind a `MeteringPlan` Protocol,
  `plan_from_record(...)` selects per-org; `PricingEngine.summarize(...)` → line-item
  `BillingSummary` (all `Decimal`). `GET /api/billing/summary`. **This is the wedge:
  bill on outcomes, not minutes/messages.**

### Stage 2 — Wedge B: channel-adaptive orchestration (`app/channels/`)
- **`Channel` interface + adapters**: `WhatsAppAdapter` **delegates to the anti-ban
  gate** (consent/window/quality/pacing/template-hygiene still enforced); `SmsAdapter`
  + `VoiceAdapter` sit behind `SmsTransport`/`VoiceTransport` Protocols with `Mock*`
  doubles. Each declares a `ChannelCapability` (rich-media, window rule, intrusiveness,
  cost). Synthesized SMS/voice carry a disclosed-AI preamble.
- **Channel-selection policy** (the brain): scores each available channel from
  `contactable` + `window_open` + `whatsapp_healthy` + `quality` + `emotion` + `intent`
  and returns a ranked, explainable `ChannelDecision`. A **cooling number** (RED /
  paused / out-of-window-without-template) scores out → **fallback** to SMS; distress/
  frustration → voice + `escalate_to_human`; high purchase intent elevates voice above
  the SMS fallback but never interrupts a healthy WhatsApp thread.
- **Orchestrator**: gathers the signals (`classify` + consent + window + `QualityWatch`),
  runs the policy, delivers, and degrades down the ranked list if a WhatsApp send is
  suppressed at the last moment — never silently drops.
- **API (additive, org-scoped)**: `GET /api/channels` (capabilities) +
  `POST /api/channels/preview` (explain a decision without sending).

---

## 3. Test & verification approach

- **188 unit tests**, fully deterministic: external dependencies (BSP, LLM, embedder,
  vector store, Redis, DB, Graph API, SMS/voice transports) sit behind Protocols with
  in-memory/MOCK doubles.
- FastAPI layer tested via `TestClient` (REST + WebSocket); migrations validated by
  Alembic **offline SQL render** (no live DB needed).
- Verified live-in-browser once (operator login, nav, Inbox live message, Deliverability
  quality dip, broadcast auto-pause) via the preview tool.

---

## 4. Known seams & caveats (NOT production-wired)

These were intentional to keep scope/tests bounded; they're the first things to wire up.
Items closed by Stages 0–2 are marked **✓ CLOSED**.

1. **Nothing is exercised against real infra**: no live Postgres/pgvector, Redis,
   Celery worker, 360dialog/Sarvam/OpenAI/Google keys, or warmed number were used.
   All "MOCK mode". Python here is 3.14 (project targets 3.11+). _(still open)_
2. ✓ **CLOSED — Webhook → engine wiring**: `webhooks.py` + `services/inbound.py` now
   handle the GET handshake + signature-verified POST end-to-end through the gate, and
   status callbacks feed `quality_watch`. (Reply engine + BSP are still MOCK doubles;
   wiring real RAG + BSP factory is the remaining production step.)
3. **DB-backed repositories** remain the main open seam: the operator API, knowledge
   store, rotation repo, and inbound repo still use in-memory singletons. The
   **patterns exist** (`PgVectorKnowledgeStore`, `DbQualityRepository`,
   `DbProtectionEventSink`, `DbOutcomeRepository`, `DbDeliverabilitySource`); each needs
   its SQL mirror + integration tests against real Postgres (testcontainers).
4. ✓ **CLOSED — `lead.created` → rotation**: composed into Meta ingestion via
   `CompositeEventSink` + `LeadCreatedHandler` (record AND auto-assign). _(Sequence
   auto-enroll hook is present but still a stub.)_
5. ✓ **CLOSED — Multi-tenancy**: `org_id` is now first-class on `contacts` +
   `conversations` (migration `0007`, backfilled) and **enforced across the operator
   API** (cross-org isolation tested). A `page_id → org_id` map drives Meta ingestion.
6. ✓ **CLOSED (selectable) — Rate limiting + protection persistence**: Redis limiter
   via `PROTECTION_USE_REDIS`; `protection_events` persisted via `DbProtectionEventSink`
   when `PROTECTION_PERSIST_EVENTS` is set. Defaults stay in-memory for offline tests.
7. **Classifier is rule-based** (deterministic stand-in for a fine-tuned model).
   _(still open)_
8. **Markdown renderer is a minimal subset** (escape-first; safe but limited).
   _(still open)_
9. ✓ **CLOSED — Structured logging**: `app/core/logging.py` implements
   `configure_logging` + `get_logger` + `RequestIdMiddleware` with `trace_id`
   contextvars and `X-Request-ID` echo.
10. **Channel transports are MOCK** (Wedge B): real SMS gateway + telephony plug in via
    `SmsTransport`/`VoiceTransport` + config/env. Pricing plans + deliverability sources
    are likewise seeded MOCK fixtures pending the `billing_plans` / counters DB wiring.

---

## 5. Recommendations

### Technical
- **Remaining seam — DB-backed repositories**: the webhook wiring, `lead.created`→
  rotation, multi-tenancy, structured logging, and Redis/DB protection are now done
  (Stage 0). What's left is replacing the in-memory operator/knowledge/rotation/inbound
  singletons with their `Db*` mirrors (patterns already exist) + integration tests
  against real Postgres (testcontainers). Then swap the MOCK reply engine + BSP factory
  + channel transports (SMS/voice) for real clients selected by env.
- **Infra**: PG+pgvector with Alembic `upgrade head` (verify HNSW build); Redis for
  rate limiting + Celery broker; run Celery worker + beat (quality poller) + the
  reminder/sequence/quality tasks; ingest the KB and embed the product catalog
  (give products an embedding column or a dedicated product vector store — the
  pgvector store currently filters `vertical/language/source`, not `kind/is_active`).
- **LLM/embeddings**: wire real Sarvam (confirm auth header) + OpenAI; cache embeddings;
  add timeouts/retries/budget guards (tenacity already present).
- **Observability**: implement `structlog` + request/trace IDs (logging.py), metrics
  (Prometheus), error tracking (Sentry), and a real `protection`/quality analytics
  feed from the DB tables.
- **CI/quality**: pin deps + lockfile, run `ruff`+`mypy`+`pytest` in CI, pre-commit;
  add integration tests with a real Postgres (testcontainers) and `respx` HTTP-mock
  tests for the BSP/LLM/Graph clients; load-test the broadcaster pacing.
- **WS at scale**: back the WebSocket hub with Redis pub/sub for multi-process deploys.
- **Markdown**: if richer org pages are needed, swap to a vetted markdown lib + `bleach`
  allow-list sanitization (keep the escape-first guarantee).

### Product / logical
- **Classifier**: replace heuristics with a fine-tuned/Sarvam emotion+intent model;
  make the buy-intent threshold per-org tunable from the console.
- **Rotation**: per-rep capacity/open-lead caps, rep timezones, SLA + reassign-on-no-
  response, strict round-robin option alongside least-loaded.
- **Sequencer**: richer step DSL, quiet-hours, A/B variants, stop-on-conversion wired to
  the `lead.intent`/sales events.
- **Broadcaster**: a per-recipient delivery table, cross-campaign dedupe, a real segment
  query engine, and scheduled/throttled ramps tied to number warm-up tier.
- **Sales**: structured price/feature grounding + multi-product comparison + objection
  handling; auto-handoff on high-value or stalled deals.
- **Protection**: behavioral/ML spam scoring, an optional challenge (captcha) flow,
  persistent + shared block lists, partner allow-lists.

### Security / compliance (DPDP + WhatsApp policy)
- **Auth hardening**: real operator store with hashed passwords + roles/RBAC, `Secure`
  + `SameSite=strict` cookies over HTTPS, short session TTL + refresh, CSRF protection
  for cookie-auth mutations; rotate `SECRET_KEY`; secrets in a vault, per-env separation.
- **DPDP**: data-retention + right-to-erasure flows, consent receipts/export, PII
  minimization in logs (guardrail masking already exists — apply at log sinks).
- **WhatsApp**: template-approval workflow + category hygiene, quality-rating alerting,
  a number warm-up SOP, and verified end-to-end opt-out (STOP) on the live number
  before scaling volume.

### Go-live runbook (short)
1. Provision PG+pgvector + Redis; `alembic upgrade head`; ingest KB + catalog.
2. Fill `.env` (360dialog, Sarvam/OpenAI, Google, Meta, operator, protection) — no
   secrets in code.
3. Get Phase-1 templates approved; warm one number; wire the WhatsApp webhook.
4. Run the pilot (`scripts/pilot.py`) on the warmed number with the **Deliverability**
   screen open; confirm consent + window gating and GREEN quality.
5. Swap stubs for real implementations (quality watch, pacer, repos, event bus); only
   then scale broadcast volume.

---

## Persistence scope (honest boundary)

The full relational schema is real and migration-managed (**13 Alembic
migrations, 19 models** incl. the new `automations` table for Smart Triggers).
That schema is the production target. What runs in tests/demo vs. what needs
real infrastructure:

| Surface | In tests / demo today | Production target |
|---|---|---|
| Operator console API (conversations, leads, pipeline, sequences, templates, broadcasts, **Smart Triggers**) | `MockOperatorRepository` — in-memory, deterministic, offline | DB-backed repo over the same models (`alembic upgrade head`) |
| RAG knowledge base | in-memory embedder/store (`LLM_PROVIDER=mock`) | PostgreSQL + **pgvector** (`kb_chunk`), real Gemini embeddings |
| Sequencer / broadcaster execution (timed step fan-out) | synchronous, single-process | **Celery + Redis** workers + beat |
| Smart Triggers engine | `InMemoryAutomationStore` (process-wide, seeded) | DB-backed store over the `automations` table (identical surface) |
| Sessions / CSRF | in-process store | Redis-backed sessions |

The MOCK-first pattern keeps every external dependency behind a Protocol with a
real implementation selected by env (`LLM_PROVIDER`, `BSP_PROVIDER`, `DATABASE_URL`,
`REDIS_URL`). Tests therefore stay fully offline and deterministic; flipping the
env vars and running `alembic upgrade head` swaps in the persistent path **without
touching the API or UI layers**. The in-memory stores and the DB models expose the
same method surface by design, so the swap is a wiring change, not a rewrite.
