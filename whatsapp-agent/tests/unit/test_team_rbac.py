"""Phase 6: team management + RBAC + auth hardening.

Proves the security checks hold end-to-end:
  * passwords are PBKDF2-hashed and verified constant-time (no plaintext store);
  * an `agent`-role user is blocked from admin mutations but can still do its job;
  * CSRF double-submit is enforced on cookie-authenticated mutations;
  * lead rotation respects per-rep open-lead capacity and timezone-aware hours.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_USERNAME", "operator")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")
os.environ.setdefault("BSP_PROVIDER", "mock")

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.api import deps  # noqa: E402
from app.core.security import hash_password, verify_password  # noqa: E402
from app.main import app  # noqa: E402
from app.sales.rotation import InMemoryRotationRepository, Rotator  # noqa: E402

OWNER = ("operator", "op-pass-123")


def _reset_team_state() -> None:
    """Fresh owner+demo seed (the store/rotator are process-wide singletons)."""
    deps._team_store = None
    deps._rotator = None


def _login(username: str, password: str) -> TestClient:
    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 204, resp.text
    client.headers.update({"X-CSRF-Token": client.cookies.get("csrf_token") or ""})
    return client


# --- password hashing --------------------------------------------------------

def test_password_hash_roundtrip_and_no_plaintext():
    stored = hash_password("s3cret-pass")
    assert stored.startswith("pbkdf2_sha256$")
    assert "s3cret-pass" not in stored          # never stored in the clear
    assert verify_password("s3cret-pass", stored) is True
    assert verify_password("wrong", stored) is False
    assert verify_password("x", None) is False  # no account / no hash
    assert verify_password("x", "garbage") is False


def test_login_uses_hashed_store_and_sets_csrf_cookie():
    _reset_team_state()
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "operator", "password": "nope"}).status_code == 401
    ok = c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"})
    assert ok.status_code == 204
    assert c.cookies.get("csrf_token")                       # readable CSRF cookie issued
    assert c.get("/api/auth/me").json()["role"] == "owner"   # env operator -> owner


# --- CSRF --------------------------------------------------------------------

def test_csrf_required_on_authenticated_mutation():
    _reset_team_state()
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "operator", "password": "op-pass-123"}).status_code == 204
    # Logged in, but no X-CSRF-Token header -> rejected by the CSRF middleware.
    blocked = c.post("/api/team/members",
                     json={"username": "x", "name": "X", "password": "p", "role": "agent"})
    assert blocked.status_code == 403 and "CSRF" in blocked.json()["detail"]


def test_csrf_not_required_for_anonymous_requests():
    # No session cookie -> CSRF is skipped so the auth layer can answer 401 (not 403).
    assert TestClient(app).post("/api/team/members", json={}).status_code == 401


# --- RBAC: an agent cannot perform admin actions -----------------------------

def _invite_agent(owner: TestClient, username="agent1", password="agent-pass-1"):
    r = owner.post("/api/team/members",
                   json={"username": username, "name": "Agent One", "password": password,
                         "role": "agent", "timezone": "Asia/Kolkata", "max_open_leads": 2})
    assert r.status_code == 201, r.text
    return r.json()


def test_agent_is_blocked_from_admin_mutations():
    _reset_team_state()
    owner = _login(*OWNER)
    _invite_agent(owner)
    agent = _login("agent1", "agent-pass-1")
    assert agent.get("/api/auth/me").json()["role"] == "agent"

    # Every admin mutation is forbidden for an agent (RBAC, not CSRF — header is set).
    forbidden = [
        ("post", "/api/team/members",
         {"username": "y", "name": "Y", "password": "p", "role": "agent"}),
        ("post", "/api/leads/contact-1/assign", {}),
        ("post", "/api/broadcasts", {"name": "X", "vertical": "education", "template_id": "t1"}),
        ("post", "/api/numbers/n1/pause", None),
    ]
    for method, path, body in forbidden:
        resp = getattr(agent, method)(path, **({"json": body} if body is not None else {}))
        assert resp.status_code == 403, f"{path} -> {resp.status_code}"
        assert "role" in resp.json()["detail"]


def test_agent_can_still_read_and_reply():
    _reset_team_state()
    owner = _login(*OWNER)
    _invite_agent(owner)
    agent = _login("agent1", "agent-pass-1")
    # Reads + conversation handling stay available to agents.
    assert agent.get("/api/team/members").status_code == 200
    assert agent.get("/api/conversations").status_code == 200
    replied = agent.post("/api/conversations/conv1/reply", json={"text": "Hello from an agent"})
    assert replied.status_code == 200


def test_owner_can_perform_admin_mutations():
    _reset_team_state()
    owner = _login(*OWNER)
    member = _invite_agent(owner, username="agent2", password="pw2")
    assert member["role"] == "agent" and "password" not in member and "password_hash" not in member
    # Promote, then remove — both admin-only and allowed for the owner.
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "admin"}).json()["role"] == "admin"
    assert owner.delete(f"/api/team/members/{member['id']}").status_code == 204


def test_owner_account_is_protected():
    _reset_team_state()
    owner = _login(*OWNER)
    assert owner.patch("/api/team/members/tm-owner", json={"role": "agent"}).status_code == 403
    assert owner.delete("/api/team/members/tm-owner").status_code == 403


# --- rotation respects capacity + timezone -----------------------------------

T_OPEN = datetime(2026, 6, 24, 10, 0, tzinfo=timezone.utc)  # Wed 10:00 UTC


def _member(mid, org, **kw):
    base = dict(id=mid, org_id=org, name=mid, vertical=None, skills=[], weight=1,
                working_hours={}, timezone=None, max_open_leads=0,
                is_available=True, is_active=True)
    base.update(kw)
    return SimpleNamespace(**base)


def _rotator(*members):
    repo = InMemoryRotationRepository()
    for m in members:
        repo.add_member(m)
    return Rotator(repo=repo), repo


def test_rotation_respects_per_rep_capacity():
    # `a` caps at 2 open leads; the 3rd lead must overflow to `b`.
    rotor, repo = _rotator(_member("a", "cap", max_open_leads=2), _member("b", "cap"))
    for i in range(3):
        rotor.assign("cap", lead_key=f"L{i}", now=T_OPEN)
    assert repo.active_count("a") == 2          # capped, not exceeded
    assert repo.active_count("b") == 1          # overflow went elsewhere


def test_rotation_queues_when_all_at_capacity():
    rotor, repo = _rotator(_member("a", "full", max_open_leads=1))
    first = rotor.assign("full", lead_key="L0", now=T_OPEN)
    second = rotor.assign("full", lead_key="L1", now=T_OPEN)
    assert first.member_id == "a"
    assert second.status == "queued" and second.member_id is None


def test_rotation_working_hours_are_timezone_aware():
    # 10:00 UTC is 15:30 in Kolkata. Hours 9–12 *local* -> outside -> queued.
    hours = {"start_hour": 9, "end_hour": 12}
    rotor, _ = _rotator(_member("ist", "tz", timezone="Asia/Kolkata", working_hours=hours))
    queued = rotor.assign("tz", lead_key="L0", now=T_OPEN)
    assert queued.status == "queued" and queued.member_id is None

    # Same wall-clock hours but evaluated in UTC -> 10:00 is inside -> assigned.
    rotor2, _ = _rotator(_member("utc", "tz2", timezone="UTC", working_hours=hours))
    assigned = rotor2.assign("tz2", lead_key="L0", now=T_OPEN)
    assert assigned.member_id == "utc"
