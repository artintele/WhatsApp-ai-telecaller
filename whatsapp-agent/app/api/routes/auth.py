"""Operator auth: session login/logout/me.

Login verifies the username/password against the team store (PBKDF2-hashed
passwords — no plaintext anywhere). On success it issues a short-lived signed
session cookie (HttpOnly, SameSite=strict, Secure outside local) plus a readable
CSRF token cookie for the double-submit check on later mutations.

Phase: 4 (hardened in Phase 6: hashed store, RBAC roles, CSRF, short TTL).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.csrf import CSRF_COOKIE
from app.api.deps import SESSION_COOKIE, get_team_store, require_operator
from app.api.schemas import LoginRequest, OperatorOut
from app.core.config import Settings, get_settings
from app.core.security import create_session, new_csrf_token, verify_password

router = APIRouter(tags=["auth"])


@router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
def login(body: LoginRequest, response: Response, settings: Settings = Depends(get_settings),
          store=Depends(get_team_store)) -> None:
    account = store.get_by_username(body.username)
    if not (account and account.is_active and verify_password(body.password, account.password_hash)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials")

    token = create_session(
        username=account.username, role=account.role, org_id=account.org_id,
        secret=settings.secret_key, ttl_seconds=settings.session_ttl_seconds,
    )
    cookie_kw = dict(secure=settings.cookie_secure, samesite="strict",
                     max_age=settings.session_ttl_seconds, path="/")
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **cookie_kw)
    # Readable by the SPA so it can echo it back in the X-CSRF-Token header.
    response.set_cookie(CSRF_COOKIE, new_csrf_token(), httponly=False, **cookie_kw)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response, _: OperatorOut = Depends(require_operator)) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.get("/me", response_model=OperatorOut)
def me(operator: OperatorOut = Depends(require_operator)) -> OperatorOut:
    return operator
