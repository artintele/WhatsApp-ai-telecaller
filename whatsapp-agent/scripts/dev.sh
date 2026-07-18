#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# One-command local run — MOCK mode with preseeded demo data.
#
#   bash scripts/dev.sh            # bootstrap (venv+deps+.env+build) then launch
#   bash scripts/dev.sh --no-build # skip the frontend rebuild (faster restarts)
#
# No Postgres, Redis, or API keys needed: every external dependency falls back to
# an in-memory MOCK double, and the in-process scheduler delivers scheduled sends.
# Serves the console + API as a single service at http://localhost:8000.
# ---------------------------------------------------------------------------
set -euo pipefail

# Resolve the app dir (parent of this script) so it runs from anywhere.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

PORT="${PORT:-8000}"
BUILD=1
[[ "${1:-}" == "--no-build" ]] && BUILD=0

echo "==> WhatsApp AI agent — local MOCK run ($APP_DIR)"

# 1) Python venv + deps (the editable install is intentionally skipped; use PYTHONPATH=.)
if [[ ! -d .venv ]]; then
  echo "==> Creating .venv"
  python3 -m venv .venv
fi
echo "==> Installing Python dependencies"
./.venv/bin/python -m pip install -q --upgrade pip
./.venv/bin/python -m pip install -q \
  "fastapi>=0.111" "uvicorn[standard]>=0.30" "pydantic>=2.7" "pydantic-settings>=2.3" \
  "httpx>=0.27" "sqlalchemy>=2.0" "alembic>=1.13" "pgvector>=0.3" "structlog>=24.1" \
  "tenacity>=8.3" "pytest>=8.2" "pytest-asyncio>=0.23" "respx>=0.21"

# 2) A MOCK .env — only if one doesn't already exist (never clobber real creds).
if [[ ! -f .env ]]; then
  echo "==> Writing a MOCK .env"
  cat > .env <<'ENV'
APP_ENV=local
BSP_PROVIDER=mock
LLM_PROVIDER=mock
DATABASE_URL=postgresql+psycopg://mock:mock@localhost:5432/wa_sales_agent
REDIS_URL=redis://localhost:6379/0
SECRET_KEY=local-dev-secret-change-me
OPERATOR_USERNAME=operator
OPERATOR_PASSWORD=local-operator-pass
PROTECTION_USE_REDIS=false
# Deliver scheduled follow-ups + activate scheduled broadcasts in-process (no Redis).
SEND_SCHEDULER=inprocess
SEND_POLL_INTERVAL_SECONDS=5
ENV
else
  echo "==> Using existing .env"
fi

# 3) Build the React console (backend serves web/dist at :8000).
if [[ "$BUILD" == "1" ]]; then
  if command -v npm >/dev/null 2>&1; then
    echo "==> Building the operator console (web/)"
    (cd web && npm install --no-audit --no-fund --silent && npm run build)
  else
    echo "!! npm not found — skipping the console build. Install Node 18+ to serve the UI at :8000."
  fi
fi

# 4) Launch.
cat <<INFO

==> Ready. Open the console:   http://localhost:${PORT}
    Login:  operator  /  local-operator-pass
    Test guide + preseeded data:  docs/LOCAL_SETUP_AND_USAGE.md
    (Ctrl-C to stop.)

INFO

exec env PYTHONPATH=. ./.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
