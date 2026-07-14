# Single-service image: build the React console, then serve it + the FastAPI API
# from one Python process. Provider-agnostic — honors $PORT (Railway / AWS App Runner /
# Fly / etc.). Build context = whatsapp-sales-agent/. Worker + beat run from the SAME
# image with a different command (see docker-compose.yml / docs/DEPLOYMENT.md).

# --- stage 1: build the operator console ---
FROM node:20-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build            # -> /web/dist

# --- stage 2: python runtime ---
FROM python:3.11-slim
WORKDIR /app

# Runtime deps installed directly (editable install was historically flaky here).
# KEEP THIS LIST IN SYNC WITH pyproject.toml [project.dependencies]. Follow-up once
# the CI docker-build job is green: switch to `pip install .` to remove the drift.
RUN pip install --no-cache-dir \
    "fastapi[standard]" "uvicorn[standard]" pydantic pydantic-settings httpx \
    sqlalchemy alembic "psycopg[binary]" pgvector structlog tenacity pypdf tzdata \
    celery redis

COPY app/ /app/app/
COPY alembic.ini /app/
COPY --from=web /web/dist /app/web/dist

ENV PYTHONPATH=/app
EXPOSE 8000
# Railway injects $PORT; default to 8000 locally.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
