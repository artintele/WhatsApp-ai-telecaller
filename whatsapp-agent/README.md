# WhatsApp AI Sales Agent — artintele.ai

A WhatsApp channel for the artintele.ai voice sales agent: a bilingual,
emotion-aware RAG agent with scheduling, follow-up sequencing, and broadcasting —
all wrapped in an **anti-ban gate** so the system stays off Meta's restriction list.

Built **only** on the official WhatsApp Business Platform (Cloud API) through a
verified BSP. No unofficial libraries (Baileys, whatsapp-web.js) — those puppet a
personal account, violate WhatsApp's terms, and are the actual cause of most bans.

## Confirmed stack

| Layer | Choice |
|---|---|
| Language / framework | **Python 3.11+ / FastAPI** |
| BSP / channel | **360dialog** (direct Cloud API reseller, low markup) |
| Database + vectors | **PostgreSQL + pgvector** (one store for relational data and the RAG KB) |
| Jobs / scheduling | **Celery + Redis** (reminders, sequence steps, quality polling) |
| AI | **Sarvam** Indic models (routine + complex) with **GPT-4o** fallback; OpenAI embeddings |
| Phase 1 verticals | **Education (EdTech) and BFSI** — both shipped as pluggable configs |

## Status

**Scaffolding only.** No feature code yet. Modules are stubs with docstrings.
The Phase 1 build order lives in [`docs/PHASE1_PLAN.md`](docs/PHASE1_PLAN.md).

## Secrets

Every secret is read from environment variables via `app/core/config.py`
(pydantic-settings). Nothing is hard-coded. Copy `.env.example` to `.env` and fill
in real values locally; `.env` is git-ignored.

```bash
cp .env.example .env
```

## Repo layout

```
.
├── app/
│   ├── main.py                 # FastAPI entrypoint (wires routers only)
│   ├── core/                   # config (env vars), logging, security
│   ├── api/routes/             # health, webhooks (inbound + status callbacks)
│   ├── db/                     # SQLAlchemy session, Base, models, migrations
│   │   └── models/             # contacts, consent_events, conversations, messages,
│   │                           #   templates, numbers, quality_events, kb_chunk, ...
│   ├── bsp/                    # BSP abstraction
│   │   ├── base.py             # provider-agnostic interface
│   │   └── providers/          # threesixty.py (360dialog impl)
│   ├── rag/                    # language ID, classify, retrieve, compose, guardrails
│   ├── services/               # conversation_router, consent, crm
│   ├── scheduling/             # booking agent, T-24h/T-2h reminders, calendar adapters
│   ├── antiban/                # gate + consent/window/quality/pacing/template stages
│   ├── sequencer/              # event-driven drips (Phase 2)
│   ├── broadcaster/            # segmented paced sends (Phase 3)
│   ├── workers/                # Celery app + tasks
│   ├── verticals/              # education/ and bfsi/ configs
│   ├── schemas/                # Pydantic payload models
│   └── utils/                  # time-window helpers
├── tests/                      # unit + integration
├── scripts/                    # dev/ops scripts
├── docs/                       # PHASE1_PLAN.md, architecture notes
├── pyproject.toml
├── .env.example
└── .gitignore
```

## Local setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # then fill in real values
uvicorn app.main:app --reload
```

### Run on localhost with NO infra (MOCK mode)

The app boots and serves the full operator API, channel orchestration, RAG fetch,
protection, and the public org page with **no live Postgres / Redis / vendor keys** —
every external dependency falls back to an in-memory double. Set in `.env`:

```env
BSP_PROVIDER=mock
DATABASE_URL=postgresql+psycopg://mock:mock@localhost:5432/wa_sales_agent  # never connected in mock mode
REDIS_URL=redis://localhost:6379/0                                         # never connected in mock mode
SECRET_KEY=local-dev-secret-key-change-me
OPERATOR_USERNAME=operator
OPERATOR_PASSWORD=local-operator-pass
PROTECTION_USE_REDIS=false
```

Then `uvicorn app.main:app --port 8000` and verify:

```bash
curl localhost:8000/health                       # {"status":"ok"}
# log in (stores a session cookie), then hit an org-scoped endpoint:
curl -c jar -X POST localhost:8000/api/auth/login -H 'Content-Type: application/json' \
     -d '{"username":"operator","password":"local-operator-pass"}'
curl -b jar localhost:8000/api/channels           # configured channels + capabilities
curl -b jar localhost:8000/api/billing/summary    # outcome-based billing summary
```

Interactive API docs are at `localhost:8000/docs`.

### Full production mode

Requires a local PostgreSQL (with the `pgvector` extension) and Redis, plus real vendor
keys in `.env`. Run DB migrations with Alembic (`alembic upgrade head`) before first boot.

## Anti-ban discipline (why the gate exists)

On the official API, Meta does **not** ban you for using AI. It restricts you when
you message people who never opted in, or when your quality rating drops (blocks /
"report spam"). Every outbound message therefore passes the gate in `app/antiban/`:
consent check → 24h session-window check → quality watch → pacing/number rotation →
template hygiene, with a delivered/read/blocked/reported feedback loop that throttles
automatically. See the build spec and `docs/PHASE1_PLAN.md`.

## License

Proprietary — artintele.ai. Internal use.
