"""CSRF protection (double-submit cookie) for the cookie-authenticated API.

On login we set a readable ``csrf_token`` cookie alongside the HttpOnly session
cookie. The SPA echoes that value in the ``X-CSRF-Token`` header on every
state-changing request; this middleware rejects mutating ``/api`` requests whose
header doesn't match the cookie.

It only engages when a session cookie is present — an unauthenticated mutation is
left for the auth layer to reject (401), so the control adds CSRF defense without
changing the response for anonymous callers.

Phase: 6.
"""

from __future__ import annotations

import hmac

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.deps import SESSION_COOKIE

CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
# Public mutating endpoints that establish/clear the session themselves.
EXEMPT_PATHS = {"/api/auth/login"}


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if (
            request.method in SAFE_METHODS
            or not request.url.path.startswith("/api/")
            or request.url.path in EXEMPT_PATHS
            or not request.cookies.get(SESSION_COOKIE)  # anonymous -> auth layer handles it
        ):
            return await call_next(request)

        cookie_token = request.cookies.get(CSRF_COOKIE)
        header_token = request.headers.get(CSRF_HEADER)
        if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
            return JSONResponse(status_code=403, content={"detail": "CSRF token missing or invalid"})
        return await call_next(request)
