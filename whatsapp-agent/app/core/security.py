"""Operator session signing/verification + webhook signature helpers.

Sessions are stateless signed tokens (HMAC-SHA256 over a small JSON payload, keyed
by ``SECRET_KEY``). The token only carries the operator's username + role + expiry —
no secret value is ever embedded or returned.

Phase: 4.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

DEFAULT_TTL_SECONDS = 8 * 3600

# Password hashing — PBKDF2-HMAC-SHA256 (stdlib only; no native build dependency).
# Stored format: "pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64>". The salt is
# per-password; verification is constant-time.
_PBKDF2_ITERATIONS = 200_000


def hash_password(password: str, *, iterations: int = _PBKDF2_ITERATIONS,
                  salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64e(salt)}${_b64e(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$", 3)
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    try:
        expected = _b64d(hash_b64)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), _b64d(salt_b64), int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, expected)


def new_csrf_token() -> str:
    """Random token for the double-submit CSRF cookie/header pair."""
    return secrets.token_urlsafe(32)


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _sign(raw: str, secret: str) -> str:
    return _b64e(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())


def create_session(*, username: str, role: str, secret: str, org_id: str = "",
                   ttl_seconds: int = DEFAULT_TTL_SECONDS, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    payload = {"sub": username, "role": role, "org": org_id, "iat": issued, "exp": issued + ttl_seconds}
    raw = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    return f"{raw}.{_sign(raw, secret)}"


def verify_meta_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    """Verify Meta's ``X-Hub-Signature-256: sha256=<hex>`` over the raw request body."""
    if not header or not header.startswith("sha256=") or not app_secret:
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.split("=", 1)[1], expected)


def verify_voice_signature(raw_body: bytes, header: str | None, secret: str) -> bool:
    """Verify the voice bridge's ``X-Voice-Signature-256: sha256=<hex>`` over the raw
    body, keyed by the shared ``VOICE_WEBHOOK_SECRET``. Fail-closed: an unset secret or
    a missing/malformed header rejects the request."""
    if not header or not header.startswith("sha256=") or not secret:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.split("=", 1)[1], expected)


def sign_voice_payload(raw_body: bytes, secret: str) -> str:
    """Produce the ``sha256=<hex>`` header value for a payload (used by tests and by
    any local tooling that needs to emulate the voice repo)."""
    return "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()


def verify_session(token: str | None, *, secret: str, now: float | None = None) -> dict | None:
    if not token or "." not in token:
        return None
    raw, sig = token.split(".", 1)
    if not hmac.compare_digest(sig, _sign(raw, secret)):
        return None
    try:
        payload = json.loads(_b64d(raw))
    except (ValueError, json.JSONDecodeError):
        return None
    current = int(now if now is not None else time.time())
    if int(payload.get("exp", 0)) < current:
        return None
    return payload
