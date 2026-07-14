# Phase 1 build plan — MVP

**Scope (from build spec §9):** Cloud API via 360dialog, consent store, 24h-window
router, RAG agent (Hindi + English), scheduling with utility-template reminders,
shipped for **both** education and BFSI verticals as pluggable configs.

**Out of scope for Phase 1** (deferred): full emotion engine + escalation, sequencer,
number-pool warm-up/rotation, quality circuit-breaker, broadcaster. Stubs exist now;
logic lands in Phase 2/3.

Ordered checklist — each block depends on the ones above it.

### A. Foundation & infra
- [ ] Confirm 360dialog account + sandbox WABA; obtain phone number ID and API key
- [ ] Provision PostgreSQL with the `pgvector` extension; provision Redis
- [ ] Implement `app/core/config.py` loading (already scaffolded) and verify all env vars resolve
- [ ] Set up `app/core/logging.py` (structlog) and request/trace IDs
- [ ] Wire Celery app (`app/workers/celery_app.py`) against `REDIS_URL`

### B. Data model & migrations
- [ ] Define SQLAlchemy models: `contacts`, `consent_events` (append-only), `conversations` (`window_expires_at`), `messages`, `templates`, `quality_events`, `kb_chunk` (pgvector column)
- [ ] Alembic baseline migration; enable `vector` extension in migration
- [ ] Seed scripts for templates and a starter KB per vertical

### C. BSP integration (360dialog)
- [ ] Define provider-agnostic `BSP` interface in `app/bsp/base.py`
- [ ] Implement `app/bsp/providers/threesixty.py`: send template, send free-form, fetch quality rating, manage templates (httpx; key from settings; tenacity retries)
- [ ] `bsp/factory.py` selects provider from settings
- [ ] Submit + get approval for Phase 1 templates (utility reminders, opt-in confirmations)

### D. Webhook ingress
- [ ] `GET /webhooks` Meta handshake (validate verify token)
- [ ] `POST /webhooks` signature validation against `WHATSAPP_WEBHOOK_APP_SECRET`
- [ ] Parse inbound messages and delivery/quality status callbacks into `app/schemas/whatsapp.py` models
- [ ] Persist inbound message + update conversation `window_expires_at`

### E. Consent & 24h-window core
- [ ] `services/consent.py`: opt-in check, STOP/unsubscribe handling, DND scrub, append to `consent_events`
- [ ] `utils/time_windows.py`: 24h-window + 8 AM–9 PM send-window helpers
- [ ] `antiban/consent_gate.py` + `antiban/window_gate.py`
- [ ] Minimal `antiban/gate.py` orchestrating consent → window for Phase 1 (quality/pacing/template stages stubbed, fail-open-safe)

### F. RAG agent (Hindi + English)
- [ ] `rag/language.py`: language ID + Hinglish/romanized normalization
- [ ] `rag/llm_clients.py`: Sarvam + OpenAI clients (keys from settings)
- [ ] `rag/retrieve.py`: embeddings + top-k pgvector retrieval
- [ ] `rag/compose.py`: grounded reply with persona card + basic tone
- [ ] `rag/guardrails.py`: unsafe-content block + DPDP PII masking
- [ ] `rag/pipeline.py`: chain steps; `rag/router_model.py` routine-vs-complex routing
- [ ] Per-vertical persona card + KB in `verticals/education` and `verticals/bfsi`

### G. Conversation routing
- [ ] `services/conversation_router.py`: inbound → consent → window → RAG reply or human handoff
- [ ] `services/crm.py`: read/write the shared customer record; log intent/outcome write-back
- [ ] Outbound free-form replies sent only inside the 24h window via the gate

### H. Scheduling
- [ ] `scheduling/calendar_providers.py`: Google Calendar / Calendly adapters
- [ ] `scheduling/agent.py`: book/reschedule tool-calls; confirmations
- [ ] `scheduling/reminders.py` + Celery jobs: T-24h / T-2h utility-template reminders
- [ ] Reschedule handled as free-form inside window, written back to calendar

### I. Verticals
- [ ] `verticals/education/config.py`: LMS scheduling hooks, playbook, persona
- [ ] `verticals/bfsi/config.py`: RBI caller-identification (bot identifies itself), HMIS hooks, persona
- [ ] `ACTIVE_VERTICAL` switch validated for both

### J. Quality & verification
- [ ] Unit tests for consent gate, window logic, BSP client (respx mocks)
- [ ] Integration test: inbound webhook → RAG reply happy path (mocked BSP + LLM)
- [ ] Manual end-to-end on 360dialog sandbox number
- [ ] Confirm no secrets in source; `.env` git-ignored; ruff + mypy clean

**Definition of done (Phase 1):** an opted-in contact can message the sandbox
number in Hindi or English, get a grounded RAG reply inside the 24h window, book or
reschedule a demo, and receive T-24h/T-2h utility-template reminders — for both the
education and BFSI configs — with consent and session-window gating enforced on every
outbound send.
