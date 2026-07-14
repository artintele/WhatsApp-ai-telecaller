# Deployment (provider-agnostic)

The deploy target is **not finalized** (Railway now, possibly AWS later), so deployment
is built around a **portable contract**: a container image + a fixed set of env vars +
a migration step + three processes. Any host that can run the image and inject env vars
can run this app. Nothing below is Railway- or AWS-specific except the "Host mappings"
section at the end.

## The deploy unit — a container image

CI publishes the image to **GHCR** on every `main` push and version tag
(`.github/workflows/release.yml`):

```
ghcr.io/shashankraghuram1509/whatsapp-agent:<tag>
# tags: main | sha-<git-sha> | <semver on v* tags> | latest (on tags)
```

Immutable `sha-…` / semver tags make rollback trivial (redeploy the previous tag).
AWS users can pull GHCR directly or mirror to ECR.

## Processes (all from the one image, different commands)

| Process | Command | Notes |
|---|---|---|
| **web** | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` | serves the API, console, and the inbound webhooks. Honors `$PORT`. |
| **worker** | `celery -A app.workers.worker:celery_app worker -l info` | sequences, reminders, quality poller |
| **beat** | `celery -A app.workers.worker:celery_app beat -l info` | scheduler |

`docker-compose.yml` runs all three locally/staging and is the reference topology.

## Release step (host-agnostic)

Run **before** shifting traffic, against the target database:

```
alembic upgrade head
```

Single migration head is enforced in CI. Migrations require the `vector` extension
(managed Postgres must have **pgvector** available).

## Datastores

- **Postgres 16 + pgvector** (managed). Enable the `vector` extension.
- **Redis** (managed) — Celery broker/result backend, rate limiting, and cross-worker
  voice-event idempotency.

## Ingress / networking

- Public HTTPS to **web**. These endpoints must be reachable:
  - `GET /health` — health/readiness probe
  - `POST /webhooks` — WhatsApp inbound (signature-verified)
  - `POST /webhooks/meta/leads` — Meta Lead Ads (signature-verified)
  - **`POST /api/webhooks/voice`** — inbound from the AI voice agent (HMAC-verified)

## Environment / secrets (never in the repo)

| Var | Purpose |
|---|---|
| `DATABASE_URL` | Postgres+pgvector DSN (`postgresql+psycopg://…`) |
| `REDIS_URL` | Redis DSN |
| `SECRET_KEY` | operator session signing |
| `OPERATOR_USERNAME` / `OPERATOR_PASSWORD` | console login (until a real user store lands) |
| `BSP_PROVIDER` (+ `THREESIXTY_*`, `WHATSAPP_*`) | WhatsApp transport |
| `LLM_PROVIDER` (+ `GEMINI_API_KEY` / `OPENAI_API_KEY` / `GROQ_API_KEY` / `SARVAM_*`) | the AI brain |
| `PROTECTION_USE_REDIS=true`, `PROTECTION_PERSIST_EVENTS=true` | prod protection |
| **Voice pairing** — `VOICE_PROVIDER=http`, `VOICE_WEBHOOK_SECRET`, `VOICE_AGENT_BASE_URL`, `VOICE_AGENT_API_KEY` | bridge to the AI voice agent |

## Voice-agent pairing

The AI voice agent is a **separate deployment**; this app couples to it only through the
bridge — outbound (WA→Voice) via `VOICE_AGENT_BASE_URL`, inbound (Voice→WA) via the
HMAC-signed `/api/webhooks/voice`. Deploy them independently; only the four `VOICE_*`
vars + reachable webhook URLs connect them.

## Host mappings

### Railway (today)
- Create 3 services from the image (or repo): **web**, **worker**, **beat** (set each
  service's start command per the table above). Railway injects `$PORT` for web.
- Add the **Postgres** plugin (enable `pgvector`) and the **Redis** plugin; wire
  `DATABASE_URL`/`REDIS_URL`.
- Set the env vars above as Railway variables. Run `alembic upgrade head` as a pre-deploy
  / release command on the web service.

### AWS (later) — swap the host layer only
- Image: pull GHCR or mirror to **ECR**.
- Compute: **ECS Fargate** (or App Runner) services for web / worker / beat.
- DB: **RDS Postgres** with `pgvector` enabled. Cache: **ElastiCache Redis**.
- Ingress: **ALB** → web; TLS via ACM. Secrets: **Secrets Manager** / SSM injected as env.
- Migrations: a one-off ECS task running `alembic upgrade head` in the release phase.

Only the rollout mechanics change; the image, env contract, processes, and migration
step are identical.

## CD workflow status

Image publishing (portable) is wired. The **host-specific rollout** (Railway deploy hook
or AWS ECS deploy) is intentionally deferred until the target is finalized — it's a thin
job that references host secrets (`RAILWAY_TOKEN` or AWS creds) and calls the deploy API.
