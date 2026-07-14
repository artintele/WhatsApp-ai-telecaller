"""DB-backed repositories against a real Postgres + pgvector (migrated schema)."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from app.billing.outcomes import QUALIFIED_LEAD, DbOutcomeRepository, OutcomeRecorder


def test_migrations_applied(db):
    with db() as s:
        tables = {r[0] for r in s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public'"))}
    # A representative slice across phases (incl. pgvector-backed kb_chunk + voice-era tables).
    assert {"kb_chunk", "conversations", "outcome_events",
            "business_profiles", "protection_events"} <= tables


def test_conversations_has_ai_enabled_column(db):
    with db() as s:
        cols = {r[0] for r in s.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name='conversations'"))}
    assert "ai_enabled" in cols and "org_id" in cols


def test_outcome_repo_roundtrip_and_idempotent(db):
    # DbOutcomeRepository calls `self._session_factory()` expecting a Session, so it
    # wants the sessionmaker instance — `session_factory()` — not the module function
    # (nor the session_scope context manager `db`, used above for raw queries).
    from app.db.session import session_factory

    recorder = OutcomeRecorder(repo=DbOutcomeRepository(session_factory()))
    org = f"itest-{uuid.uuid4().hex[:8]}"
    key = f"key-{uuid.uuid4().hex[:8]}"
    recorder.record(org_id=org, type=QUALIFIED_LEAD, source="itest", idempotency_key=key)
    recorder.record(org_id=org, type=QUALIFIED_LEAD, source="itest", idempotency_key=key)  # dup

    rows = recorder.outcomes(org)
    assert len(rows) == 1 and rows[0].type == QUALIFIED_LEAD  # idempotent + persisted
