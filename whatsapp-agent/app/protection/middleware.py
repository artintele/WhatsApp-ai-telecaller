"""ProtectionMiddleware — applies inbound defense to public endpoints.

Body-free by design (rate limit + lists + header timestamp only) so it never
interferes with downstream body reads (webhook signature verification, etc.).
Spam/honeypot on submissions is applied in handlers via ``Protector.assess_submission``.

Phase: 5.
"""

from __future__ import annotations

from typing import Iterable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class ProtectionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, protector, protected_prefixes: Iterable[str],
                 exempt_prefixes: Iterable[str] = ()) -> None:
        super().__init__(app)
        self._protector = protector
        self._prefixes = tuple(protected_prefixes)
        self._exempt = tuple(exempt_prefixes)

    def _is_exempt(self, path: str) -> bool:
        # Boundary-aware: '/webhooks' matches '/webhooks' and '/webhooks/...' but NOT
        # a sibling like '/webhooks-admin'.
        return any(path == p or path.startswith(p + "/") for p in self._exempt)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith(self._prefixes):
            return await call_next(request)

        # Signature-verified webhooks (Meta / voice) skip ONLY per-IP rate limiting — the
        # HMAC signature is the trust boundary and Meta delivers from a pool of shared IPs
        # at volume, so per-IP limiting would drop legitimate webhooks. Block/allow lists
        # still apply. Volumetric DoS protection for these belongs at the edge (LB/WAF).
        decision = self._protector.inspect_request(
            ip=client_ip(request), path=path, method=request.method,
            skip_rate_limit=self._is_exempt(path),
        )
        if not decision.allowed:
            return JSONResponse({"detail": decision.reason}, status_code=decision.status)
        return await call_next(request)
