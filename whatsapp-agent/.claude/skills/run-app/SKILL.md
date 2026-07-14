---
name: run-app
description: Launch and drive the whatsapp-sales-agent locally — FastAPI backend (MOCK mode) + React/Vite operator console — and smoke/screenshot it. Use when asked to run, start, or screenshot this app, or to confirm a change works in the real app.
---

# Run the WhatsApp Sales Agent

Verified cold-start recipe (Linux container, Python 3.11, no Postgres/Redis/keys).
All paths are relative to the repo root. Run commands from there.

## 0. One-time environment setup

The editable install (`pip install -e ".[dev]"`) **fails** in a clean container:
hatchling can't determine the wheel package (the dir is `app/`, not the project
name). Install dependencies directly and run with `PYTHONPATH=.` instead.

```bash
# from the repo root
python -m venv .venv
./.venv/bin/python -m pip install -q \
  "fastapi>=0.111" "uvicorn[standard]>=0.30" "pydantic>=2.7" "pydantic-settings>=2.3" \
  "httpx>=0.27" "sqlalchemy>=2.0" "alembic>=1.13" "pgvector>=0.3" "structlog>=24.1" \
  "tenacity>=8.3" "pytest>=8.2" "pytest-asyncio>=0.23" "respx>=0.21"
```

Write the MOCK `.env` (git-ignored; every external dep falls back to an in-memory double):

```bash
cat > .env <<'ENV'
APP_ENV=local
BSP_PROVIDER=mock
DATABASE_URL=postgresql+psycopg://mock:mock@localhost:5432/wa_sales_agent
REDIS_URL=redis://localhost:6379/0
SECRET_KEY=local-dev-secret-change-me
OPERATOR_USERNAME=operator
OPERATOR_PASSWORD=local-operator-pass
PROTECTION_USE_REDIS=false
LLM_PROVIDER=mock
ENV
```

## 1. Backend (FastAPI) — launch + smoke

```bash
# Launch in the background (PYTHONPATH=. because the package isn't installed).
PYTHONPATH=. ./.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
# Wait until it answers, then smoke it.
for i in $(seq 1 20); do curl -fsS http://127.0.0.1:8000/ >/dev/null 2>&1 && break; sleep 0.5; done
curl -fsS http://127.0.0.1:8000/                      # {"service":"whatsapp-sales-agent","env":"local"}
```

Drive the auth + CSRF flow (mutations need the double-submit `X-CSRF-Token` header
that login sets as a readable cookie):

```bash
B=http://127.0.0.1:8000; JAR=/tmp/wa-cookies.txt
curl -s -o /dev/null -w "no-session -> %{http_code}\n" $B/api/conversations      # 401
curl -fsS -c $JAR -X POST $B/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"operator","password":"local-operator-pass"}' -o /dev/null -w "login -> %{http_code}\n"  # 204
CSRF=$(awk '/csrf_token/{print $7}' $JAR)
curl -fsS -b $JAR $B/api/auth/me                                                 # role: owner
curl -fsS -b $JAR -H "X-CSRF-Token:$CSRF" -H 'Content-Type: application/json' \
  -X POST $B/api/buy-intent/score -d '{"text":"I want to enroll now"}'           # is_buy_intent: true
```

Swagger UI is at `http://127.0.0.1:8000/docs`. Login: `operator` / `local-operator-pass`
(seeded as the org **owner**; org `org-demo`).

## 2. Operator console (React/Vite) — launch

```bash
cd web && npm install        # first time only
npm run dev -- --host 127.0.0.1 --port 5173    # proxies /api -> :8000
# Typecheck + production build (no server): npm run build
```

## 3. Drive the UI in a browser (screenshots)

Chromium is pre-installed at `/opt/pw-browsers`; install Playwright but **do not**
run `playwright install` — the pip build wants a newer browser build than ships
here, so pass `executable_path` to the bundled Chromium instead.

```bash
./.venv/bin/pip install -q playwright
CHROME=$(find /opt/pw-browsers -maxdepth 3 -name chrome | head -1)   # e.g. .../chromium-1194/chrome-linux/chrome
```

```python
# drive.py — log in and screenshot Inbox / Buy-intent / Team. Run: PYTHONPATH=. ./.venv/bin/python drive.py
import os
from playwright.sync_api import sync_playwright

CHROME = os.popen("find /opt/pw-browsers -maxdepth 3 -name chrome | head -1").read().strip()
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, executable_path=CHROME)
    pg = b.new_page(viewport={"width": 1280, "height": 800})
    pg.goto("http://127.0.0.1:5173/", wait_until="networkidle")
    pg.screenshot(path="/tmp/01-login.png")
    pg.locator("input").nth(0).fill("operator")
    pg.locator("input[type=password]").fill("local-operator-pass")
    pg.get_by_role("button", name="Sign in").click()
    pg.wait_for_selector("text=Escalation queue")
    pg.screenshot(path="/tmp/02-inbox.png", full_page=True)
    pg.get_by_role("link", name="Buy intent").click()   # admin-only nav (owner/admin)
    pg.wait_for_selector("text=Buy-intent tuning")
    pg.screenshot(path="/tmp/03-buy-intent.png", full_page=True)
    b.close()
```

Always **look at the screenshot** — a blank frame means the SPA failed to mount.

## 4. Tests (run at the end of a change)

```bash
PYTHONPATH=. ./.venv/bin/python -m pytest tests/unit -q          # full suite
# Offline migration render (no live DB):
DATABASE_URL='postgresql+psycopg://u:p@localhost/wa' \
  PYTHONPATH=. ./.venv/bin/python -m alembic upgrade head --sql | grep 'CREATE TABLE'
```

## Notes / gotchas

- **`PYTHONPATH=.` everywhere** for python/pytest/alembic — the package isn't pip-installed.
- **`pgvector`** must be installed or `app.db.models` import fails (`No module named 'pgvector'`).
- **CSRF**: only enforced on cookie-authenticated mutating `/api` requests; anonymous
  requests still get 401 (not 403). Echo the `csrf_token` cookie in `X-CSRF-Token`.
- **RBAC**: roles owner/admin/agent. Agents are blocked (403) from admin mutations
  (team, rotation, broadcasts, numbers, mock simulators).
- **Background servers** persist across turns; kill with `pkill -f 'uvicorn app.main'`
  and `pkill -f vite` when done.
