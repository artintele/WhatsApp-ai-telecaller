"""FastAPI entrypoint. Wires routers only — no business logic here.

Run: `uvicorn app.main:app --reload`
"""

from fastapi import Depends, FastAPI

from app.api.deps import require_operator
from app.api.routes import (
    analytics,
    appointments,
    auth,
    automations,
    demo,
    billing,
    broadcasts,
    buy_intent,
    channels,
    contacts,
    content,
    conversations,
    health,
    knowledge,
    leads,
    meta_leads,
    mock,
    numbers,
    onboarding,
    org_display,
    playbooks,
    playground,
    rotation,
    sequences,
    team,
    templates,
    tools,
    voice_webhook,
    webhooks,
    ws,
)
from app.api.csrf import CSRFMiddleware
from app.core.config import get_settings
from app.core.logging import RequestIdMiddleware, configure_logging
from app.protection import (
    PROTECTED_PREFIXES,
    WEBHOOK_EXEMPT_PREFIXES,
    ProtectionMiddleware,
    get_protector,
)

settings = get_settings()
configure_logging(settings.log_level)

app = FastAPI(title="WhatsApp AI Sales Agent", version="0.7.0")


@app.on_event("startup")
def _hydrate_production_stores() -> None:
    """Production (REPO_BACKEND=db): load persisted tuning (buy-intent threshold /
    hot terms) and install the persistence hook BEFORE the first request, so a
    tuning change made right after boot is never lost."""
    if settings.repo_backend == "db":
        from app.api.deps import get_business_profiles

        get_business_profiles()  # hydrates buy-intent + installs the persist hook


@app.on_event("startup")
async def _start_send_scheduler() -> None:
    """SEND_SCHEDULER=inprocess: run a background loop that delivers due follow-ups
    (sequences/playbooks) and activates scheduled broadcasts — no Redis needed. The
    Celery path (SEND_SCHEDULER=celery) is driven by the worker process instead."""
    if settings.send_scheduler != "inprocess":
        return
    import asyncio

    from app.api.deps import get_repo
    from app.bsp.factory import get_bsp
    from app.scheduling.dispatcher import run_once

    async def _loop() -> None:
        while True:
            try:
                await run_once(get_repo(), get_bsp(settings))
            except Exception:  # noqa: BLE001 — a bad tick must not kill the loop
                pass
            await asyncio.sleep(settings.send_poll_interval_seconds)

    app.state._send_task = asyncio.create_task(_loop())

# Cross-cutting inbound defense on all public endpoints (rate limit + lists).
# Signature-verified webhooks are exempt from per-IP limiting (see middleware).
app.add_middleware(ProtectionMiddleware, protector=get_protector(),
                   protected_prefixes=PROTECTED_PREFIXES, exempt_prefixes=WEBHOOK_EXEMPT_PREFIXES)
# CSRF double-submit check on cookie-authenticated mutating /api requests.
app.add_middleware(CSRFMiddleware)
# Trace-id propagation for structured logs (outermost so every request gets one).
app.add_middleware(RequestIdMiddleware)

app.include_router(health.router, tags=["health"])
app.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])
# Public Meta Lead Ads webhook (signature-verified, rate-limited; no operator auth).
app.include_router(meta_leads.router, prefix="/webhooks")
# Public voice-bridge webhook (HMAC-verified, idempotent; /api prefix => rate-limited,
# CSRF-exempt since it carries no session cookie). No operator auth.
app.include_router(voice_webhook.router, prefix="/api/webhooks")
# Public org display page (sanitized markdown, rate-limited via the /p prefix).
app.include_router(org_display.public_router)

# Operator dashboard API. Auth is public for login; everything else requires a session.
app.include_router(auth.router, prefix="/api/auth")
for module in (conversations, contacts, sequences, broadcasts, templates, numbers, analytics,
               knowledge, rotation, billing, channels, onboarding, playground, team, buy_intent,
               leads, tools, automations, playbooks, content):
    app.include_router(module.router, prefix="/api", dependencies=[Depends(require_operator)])
# Org-page editor (operator-auth).
app.include_router(org_display.editor_router, prefix="/api", dependencies=[Depends(require_operator)])
# WebSocket validates the session cookie itself.
app.include_router(ws.router, prefix="/api")

# MOCK-only simulation endpoints to drive live dashboard behaviors.
if settings.bsp_provider == "mock":
    app.include_router(mock.router, prefix="/api", dependencies=[Depends(require_operator)])

# Appointments + two-phone demo backend. Mixed auth (operator GET, X-Demo-Key
# mutations, open reads), so these register WITHOUT the router-level session
# dependency — and, like every router here, BEFORE the SPA catch-all below, so
# /demo and /api/demo/* take precedence over it.
app.include_router(appointments.router, prefix="/api")
app.include_router(demo.router, prefix="/api")
app.include_router(demo.page_router)


@app.get("/healthz")
def healthz() -> dict[str, object]:
    # Booleans only — never the secret values. Lets you confirm which env vars the
    # running deploy actually picked up (e.g. operator login / LLM key).
    from app.rag.llm_clients import has_llm_key

    return {
        "service": "whatsapp-sales-agent",
        "env": settings.app_env,
        "operator_login_configured": bool(settings.operator_password),
        "bsp_provider": settings.bsp_provider,
        "llm_provider": settings.llm_provider,
        "llm_key_configured": has_llm_key(settings),
    }


# Serve the built React console (web/dist) from the API when present (single-service
# deploy, e.g. Railway). Same origin => session cookie / CSRF / WebSocket all work.
# Absent in dev/tests, where the root returns the service JSON instead.
from pathlib import Path  # noqa: E402

from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if (_DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=str(_DIST / "assets")), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{spa_path:path}", include_in_schema=False)
    def spa(spa_path: str = "") -> FileResponse:
        # API/webhook/ws routes are registered earlier and take precedence; everything
        # else falls through to the SPA so client-side routes survive a refresh.
        return FileResponse(str(_DIST / "index.html"))
else:
    @app.get("/")
    def root() -> dict[str, str]:
        return {"service": "whatsapp-sales-agent", "env": settings.app_env}
