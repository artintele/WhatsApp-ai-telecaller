"""Shared fixtures for unit tests.

These tests exercise pure logic over ORM objects — no database. ``FakeSession``
captures ``.add()`` calls so consent-event writes can be asserted without a flush.
"""

from __future__ import annotations

import copy
import os
import uuid
from typing import Any

import pytest

# --- deterministic test environment -----------------------------------------
# Force MOCK mode and neutralize provider API keys BEFORE any app/settings import,
# so a developer's populated `.env` (or a CI runner that injects a real key) can't
# flip behavior — e.g. building a real embedder instead of the in-memory MOCK. Env
# vars take precedence over the `.env` file in pydantic-settings, so setting these
# to "" makes the suite behave as a clean checkout regardless of host.
os.environ["BSP_PROVIDER"] = "mock"
os.environ["VOICE_PROVIDER"] = "mock"   # a dev .env with "http" must not leak in
os.environ["REPO_BACKEND"] = "mock"     # ...nor a production .env with "db"
os.environ["APP_ENV"] = "local"
os.environ["PROTECTION_USE_REDIS"] = "false"
os.environ["PROTECTION_PERSIST_EVENTS"] = "false"
os.environ["LLM_PROVIDER"] = "mock"
for _key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY", "SARVAM_API_KEY",
             "VOICE_AGENT_BASE_URL", "VOICE_AGENT_API_KEY"):
    os.environ[_key] = ""
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://u:p@localhost/wa")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")
os.environ.setdefault("OPERATOR_PASSWORD", "op-pass-123")

from app.db.models.contact import Contact  # noqa: E402
from app.db.models.conversation import Conversation  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_shared_state():
    """Snapshot + restore the process-wide mutable singletons around every test so a
    test that mutates the business profile or buy-intent tuning can't leak into another
    (the operator API runs on in-memory singletons shared across the suite)."""
    try:
        from app.api import deps
        from app.sales import buy_intent
    except Exception:
        yield
        return

    profiles = deps.get_business_profiles()
    snapshot = copy.deepcopy(profiles)
    hot_terms = copy.deepcopy(buy_intent._ORG_HOT_TERMS)
    thresholds = copy.deepcopy(buy_intent._ORG_THRESHOLD)
    try:
        yield
    finally:
        profiles.clear()
        profiles.update(copy.deepcopy(snapshot))   # restore in place (refs stay valid)
        buy_intent._ORG_HOT_TERMS.clear()
        buy_intent._ORG_HOT_TERMS.update(hot_terms)
        buy_intent._ORG_THRESHOLD.clear()
        buy_intent._ORG_THRESHOLD.update(thresholds)


class FakeSession:
    """Minimal stand-in for a SQLAlchemy Session: records added instances."""

    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, instance: Any) -> None:
        self.added.append(instance)


@pytest.fixture
def session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def contact() -> Contact:
    return Contact(
        id=uuid.uuid4(),
        wa_id="919812345678",
        vertical="education",
        is_opted_in=False,
        is_unsubscribed=False,
    )


@pytest.fixture
def conversation() -> Conversation:
    return Conversation(
        id=uuid.uuid4(),
        contact_id=uuid.uuid4(),
        vertical="education",
        state="open",
    )
