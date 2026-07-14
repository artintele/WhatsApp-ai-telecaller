"""Integration tests — exercise the Db*/Redis implementations against REAL infra.

These run in CI against Postgres+pgvector and Redis service containers (after
`alembic upgrade head`). Locally they SKIP unless those services are reachable, so
`pytest` stays green on a laptop with no infra. This is where the deferred DB-backed
repositories get real coverage.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text


@pytest.fixture(scope="session")
def db():
    """The app's session_scope, gated on a reachable Postgres (bounded connect so a
    laptop with no DB skips in ~3s instead of hanging on a TCP timeout)."""
    from sqlalchemy import create_engine

    from app.core.config import get_settings

    try:
        engine = create_engine(get_settings().database_url, connect_args={"connect_timeout": 3})
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        engine.dispose()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"live Postgres not reachable ({exc}); set DATABASE_URL to a real DB")
    from app.db.session import session_scope
    return session_scope


@pytest.fixture(scope="session")
def redis_client():
    url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    try:
        import redis
        client = redis.Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3)
        client.ping()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"live Redis not reachable ({exc})")
    return client
