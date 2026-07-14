# Onboarding — WhatsApp AI Sales Agent

Handoff guide for a developer picking up this project. Read this top-to-bottom once,
then keep the **Development conventions** section open while you work.

---

## 1. What this is

A WhatsApp-first AI sales agent on the **official WhatsApp Business Platform** (Cloud API
via the 360dialog BSP). It is multi-tenant (org-scoped), emotion-aware, grounded in a
per-org knowledge base (RAG), and every outbound message passes an **anti-ban gate**
(consent → 24h window → quality → pacing → template hygiene).

**Strategic positioning** (informs design decisions):
- We do **not** compete on per-minute price or human-impersonation.
- **Wedge A** — sell deliverability + outcomes, not minutes/messages.
- **Wedge B** — channel-adaptive orchestration (one brain picks WhatsApp / SMS / voice).
- Disclosed-AI with human handoff is a **feature**. Numbers are **dedicated per org**
  (never a shared warm pool).

Stack: **Python 3.11+ / FastAPI / SQLAlchemy 2.0 / Alembic / PostgreSQL + pgvector /
Celery + Redis / httpx / structlog / pytest**. Operator console: **React + Vite + TS**
in `web/`. Swappable LLM brain: **Sarvam / Gemini / OpenAI / Groq**.

The deepest reference is [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) — read it after this.

---

## 2. Repository layout

This GitHub repo contains the WhatsApp agent app at the repo
root. **All commands below assume you
are at the repo root.** Default branch: `main`.

```
.
├── app/
│   ├── api/            # FastAPI routes, deps, mock_data (operator console API + WS)
│   ├── antiban/        # the outbound gate: consent/window/quality/pacing/template
│   ├── actions/        # payment-link + location action tools (hosted links; no card data)
│   ├── agent/          # tool registry + Tool protocol; playground (sandbox chat)
│   ├── analytics/      # deliverability SLA reporter (Wedge A)
│   ├── billing/        # outcome attribution + pluggable metering (Wedge A)
│   ├── bsp/            # provider-agnostic BSP transport (360dialog + MOCK)
│   ├── channels/       # channel-adaptive orchestration (Wedge B): wa/sms/voice + policy
│   ├── core/           # config (env), security (sessions), logging (trace ids)
│   ├── db/             # SQLAlchemy models + Alembic migrations (0001–0011)
│   ├── ingestion/      # onboarding: website crawler (SSRF-guarded) / PDF / image → kb_chunk
│   ├── protection/     # inbound defense: rate limit, spam, bot, lists
│   ├── rag/            # knowledge_fetch, multilingual, classify, llm_clients (providers)
│   ├── sales/          # AI sales agent, catalog, intent, lead rotation, events
│   ├── scheduling/     # calendar providers, booking agent, reminders
│   ├── services/       # consent, conversation_router (24h window), inbound processor, crm
│   └── ...
├── tests/unit/         # 229 deterministic offline tests (pytest)
├── web/                # React operator console (Vite + TS)
├── docs/PROJECT_STATUS.md
├── .env.example        # copy to .env (git-ignored)
└── pyproject.toml
```

---

## 3. Local setup (MOCK mode — no infra needed)

The whole app boots and serves with **no live Postgres / Redis / vendor keys** — every
external dependency falls back to an in-memory MOCK double.

```bash
# from the repo root
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1   |  bash: source .venv/Scripts/activate
pip install -e ".[dev]"          # installs runtime + dev deps (pytest, respx, ruff, mypy)
cp .env.example .env             # then set the MOCK values below
```

Minimum `.env` for MOCK mode (these connection strings are never dialed in mock mode):

```env
APP_ENV=local
BSP_PROVIDER=mock
DATABASE_URL=postgresql+psycopg://mock:mock@localhost:5432/wa_sales_agent
REDIS_URL=redis://localhost:6379/0
SECRET_KEY=local-dev-secret-change-me
OPERATOR_USERNAME=operator
OPERATOR_PASSWORD=local-operator-pass
PROTECTION_USE_REDIS=false
# AI brain — pick one provider; only its key is needed:
LLM_PROVIDER=gemini
GEMINI_API_KEY=...               # or set LLM_PROVIDER=openai/groq/sarvam + that key
```

### Run

```bash
# Backend API (terminal 1)
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
#   API root:  http://localhost:8000/
#   Swagger:   http://localhost:8000/docs   <-- exercise every endpoint here

# Operator console UI (terminal 2)
cd web && npm install && npm run dev          # http://localhost:5173  (proxies /api -> :8000)
#   Windows + "running scripts is disabled": use `npm.cmd run dev`, or
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Log in with `operator` / `local-operator-pass`. Session is scoped to org `org-demo`.

### Test (do this at the end of every change/phase — project rule)

```bash
./.venv/Scripts/python.exe -m pytest tests/unit -q          # expect: 229 passed

# Validate migrations WITHOUT a live DB (offline SQL render):
DATABASE_URL='postgresql+psycopg://u:p@localhost/wa' \
  ./.venv/Scripts/python.exe -m alembic upgrade head --sql | grep 'CREATE TABLE'
```

> Note: the checked-in venv is Python 3.14; the project targets 3.11+. `pypdf` is declared
> in `pyproject` but may not be installed in an old venv — run `pip install -e ".[dev]"`.
> Real PDF ingestion needs it; tests use a MOCK extractor so the suite passes without it.

---

## 4. Development conventions (follow these exactly)

These are hard rules established across the build. New work must conform:

1. **Extend existing modules; don't fork new parallel ones.** Reuse `knowledge_fetch`
   for all retrieval, the anti-ban `gate` for all sends, the existing takeover mutation,
   `team_members`, the dual-model router, etc.
2. **Every external dependency sits behind a Protocol with a MOCK double** (BSP, LLM,
   embedder, vector store, Redis, HTTP, PDF, multimodal, payment, SMS/voice). The real
   impl is selected by config. This keeps the suite deterministic and **offline**.
3. **Real keys come from env only** (`app/core/config.py` / `.env`). Never hard-code a
   secret; never return secrets in API responses. `.env` is git-ignored.
4. **Everything is org-scoped.** Reads/mutations take `org_id`; org comes from the
   authenticated session, never the request body. One org must never read another's data.
5. **Add tests with every change**, and **run the full suite at the end of every phase**
   even if not asked. Keep all tests green (currently **229**).
6. **Migrations** are validated by the offline `alembic upgrade head --sql` render (no
   live DB). Use deterministic constraint names (see `app/db/base.py`).
7. **One logical stage per commit.** Commit message style: `Phase N: <what>`. End commit
   messages with the trailer:
   `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`
8. **Don't break the public API contracts the React console depends on** without flagging.
9. Payment tools generate **hosted links only** — never receive/store card data (stay out
   of PCI scope). The website crawler is **SSRF-guarded** — keep those guards intact.

---

## 5. What's built (phases)

- **Phases 1–5:** data model, BSP, consent + 24h window, anti-ban gate, RAG (multilingual,
  emotion, escalation), scheduling, sequencer, broadcaster, operator console (REST + WS +
  React), Meta Lead Ads + lead rotation, inbound protection, public org page.
- **Stage 0 (hardening):** `org_id` first-class on contacts/conversations, org-scoping
  enforced everywhere, WhatsApp webhook wired end-to-end, structured logging + trace ids,
  Redis limiter + DB protection sink (selectable).
- **Wedge A:** outcome attribution, deliverability SLA reporter, pluggable metering.
- **Wedge B:** channel interface (WhatsApp/SMS/voice) + selection policy with fallback.
- **Phase 6:**
  - Swappable LLM provider (`LLM_PROVIDER` = sarvam | gemini | openai | groq).
  - Business onboarding ingestion (website crawler / PDF / image → `kb_chunk`, with
    provenance + dedupe) + `business_profiles` model.
  - Payment-link + location action tools (through the gate).
  - Operator chat upgrade: per-conversation AI on/off (silent when off), takeover/hand-back,
    live typing over WS, multi-type composer, and a sandbox **Playground** (`/playground/chat`).

DB schema: migrations `0001`–`0011`.

---

## 6. What's pending / deferred (good first tasks)

These are intentionally not done yet — the patterns exist; wire them up:

1. **React console screens** for the Phase-6 backends (the APIs exist + are tested, the UI
   isn't): onboarding (paste text / add URLs / upload PDFs+images / per-source status),
   the multi-type composer + AI toggle + typing indicator in the Inbox, and the **Playground**
   screen. Endpoints: `/api/onboarding/*`, `/api/conversations/{id}/ai|handback|typing`,
   `/api/playground/chat`.
2. **DB-backed repositories** — the operator API, knowledge store, rotation, and inbound
   repos still use in-memory singletons. `Db*` patterns already exist
   (`DbOutcomeRepository`, `DbQualityRepository`, `DbProtectionEventSink`,
   `DbDeliverabilitySource`, `DbKnowledgeWriter`). Add SQL mirrors + integration tests
   against a real Postgres (testcontainers).
3. **Wire real infra**: PG + pgvector (`alembic upgrade head`), Redis, Celery worker/beat,
   real vendor keys; ingest a KB and embed the catalog. Then swap the MOCK reply engine +
   BSP factory + channel transports (SMS/voice) + payment providers for real clients.
4. **Crawler DNS-rebinding**: the SSRF guard resolves-and-validates + disables redirects,
   but doesn't pin the socket to the validated IP (flagged in `app/ingestion/website.py`).
   Close it with a custom transport if you crawl untrusted URLs at scale.
5. **Classifier** is rule-based (deterministic stand-in) — replace with a fine-tuned model
   when ready.
6. Tag a release once a coherent milestone lands (`pyproject`/`app.main` version strings
   are still `0.1.0`; last git tag is `v0.2.0`).

---

## 7. Security notes

- Secrets live in `.env` (git-ignored) and are read via `app/core/config.py`. Never commit
  a real key. Rotate any key that has been shared in chat/logs.
- Operator auth is a single env credential today (HMAC session cookie). Production needs a
  real operator store with hashed passwords + RBAC, `Secure`/`SameSite=strict` cookies over
  HTTPS, and CSRF protection — see PROJECT_STATUS.md §Security.
- DPDP/WhatsApp policy: consent ledger + instant STOP exist; template-approval, retention,
  and right-to-erasure flows are still to wire.

---

## 8. Where to look first

| You want to… | Start here |
|---|---|
| Understand the whole system + recommendations | `docs/PROJECT_STATUS.md` |
| Add an outbound feature | `app/antiban/gate.py` (everything sends through it) |
| Add retrieval / KB | `app/rag/fetch.py` (`knowledge_fetch` — the only retrieval path) |
| Change the LLM brain | `app/rag/llm_clients.py` (`build_router` / `LLM_PROVIDER`) |
| Operator API + console data | `app/api/routes/*` + `app/api/mock_data.py` |
| See how tests fake externals | any `tests/unit/test_*.py` (Protocols + MOCK doubles) |
