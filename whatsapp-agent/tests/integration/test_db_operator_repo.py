"""DbOperatorRepository + production stores against a real migrated Postgres.

The restart-survival story in test form: everything written through the
production data layer must be readable through a FRESH repository instance
(same as a process restart, minus the process).
"""

from __future__ import annotations

import uuid

import pytest

from app.api.db_repo import DbOperatorRepository
from app.api.prod_stores import DbAutomationStore, DbBusinessProfiles, DbTeamStore
from app.automation.engine import Automation
from app.team.store import Member

ORG = f"it-org-{uuid.uuid4().hex[:8]}"  # isolated tenant per test run
# contacts.wa_id is GLOBALLY unique (uq_contacts_wa_id), so phone numbers must be
# fresh per run too — a rerun with fixed numbers would violate the constraint.
_BASE = 910000000000 + int(uuid.uuid4().hex[:6], 16) % 89999999000


def _phone(n: int) -> str:
    return f"+{_BASE + n}"


@pytest.fixture()
def repo(db):
    return DbOperatorRepository()


def test_lead_survives_a_new_repo_instance(repo):
    detail = repo.create_lead(name="IT Lead", phone=_phone(1), org_id=ORG)
    assert detail["stage"] == "new_lead"
    fresh = DbOperatorRepository()  # a "restart"
    got = fresh.get_conversation(detail["id"], org_id=ORG)
    assert got is not None
    assert got["contact"]["contact_label"].startswith("IT Lead")


def test_resolve_dedupes_by_phone(repo):
    first = repo.resolve_contact_conversation(ORG, _phone(2)[:3] + " " + _phone(2)[3:8] + "-" + _phone(2)[8:], name="Dedupe")
    again = repo.resolve_contact_conversation(ORG, _phone(2)[1:])
    assert first["created"] is True
    assert again["created"] is False
    assert again["contact_id"] == first["contact_id"]


def test_stage_and_timeline_roundtrip(repo):
    detail = repo.create_lead(name="Stage", phone=_phone(3), org_id=ORG)
    repo.set_stage(detail["id"], "contacted", org_id=ORG)
    repo.record_channel_message(detail["id"], channel="voice", direction="inbound",
                                body="Call completed · appointment_booked", org_id=ORG)
    got = DbOperatorRepository().get_conversation(detail["id"], org_id=ORG)
    assert got["stage"] == "contacted"
    assert any(m.get("channel") == "voice" for m in got["messages"])


def test_sequence_enroll_and_anchor(repo):
    repo.create_sequence({"key": f"it-seq-{ORG}", "name": "IT seq",
                          "steps": [{"offset_hours": 0, "text": "hi"},
                                    {"offset_hours": -24, "anchor": "appointment",
                                     "text": "reminder"}]}, org_id=ORG)
    detail = repo.create_lead(name="Enrollee", phone=_phone(4), org_id=ORG)
    enr = repo.enroll_contact(ORG, detail["contact_id"], f"it-seq-{ORG}",
                              anchor_at="2030-01-02T10:00:00+05:30")
    assert enr is not None and enr["state"] == "active"
    assert len(enr["schedule"]) == 2  # anchored reminder computed and persisted


def test_automation_store_roundtrip(db):
    store = DbAutomationStore()
    rule = store.add(Automation(id="", org_id=ORG, name="IT rule", when="call_completed",
                                then="start_sequence", params={"sequence_key": "x"},
                                match={"disposition": "appointment_booked"}))
    fresh = DbAutomationStore().get(rule.id)
    assert fresh is not None and fresh.match == {"disposition": "appointment_booked"}
    assert DbAutomationStore().toggle(rule.id, False).enabled is False
    assert DbAutomationStore().delete(rule.id) is True


def test_profile_and_team_roundtrip(db):
    profiles = DbBusinessProfiles()
    profiles[ORG] = {"name": "IT Clinic", "role_mode": "receptionist",
                     "qualification_questions": ["Which doctor?"]}
    again = DbBusinessProfiles()[ORG]
    assert again["name"] == "IT Clinic"
    assert again["role_mode"] == "receptionist"  # JSONB passthrough field

    team = DbTeamStore()
    m = team.add(Member(id="", org_id=ORG, username=f"it-{ORG}", role="agent",
                        name="IT Agent", password_hash="x"))
    assert DbTeamStore().get_by_username(f"it-{ORG}").name == "IT Agent"
    assert DbTeamStore().delete(m.id) is True


def test_kb_ingest_writes_real_chunks_with_vertical(db):
    """Regression: /onboarding/ingest/text used to 500 in production
    (REPO_BACKEND=db) — get_ingestion_service() always built an
    InMemoryKnowledgeWriter, which handed real KBChunk inserts a caller that
    never set the NOT NULL `vertical` column. DbKnowledgeWriter must be the
    one actually reached, and it must persist rows the pgvector search sees."""
    import asyncio

    from app.db.models.kb_chunk import fit_embedding
    from app.ingestion.base import NormalizedDoc
    from app.ingestion.writer import DbKnowledgeWriter
    from app.rag.fetch import PgVectorKnowledgeStore

    class _StubEmbedder:
        # 1536 dims (larger than the 1024 column) reproduces the exact shape
        # a real Gemini/OpenAI embedder returns — the writer must fit it down.
        async def embed(self, texts):
            return [[0.1] * 1536 for _ in texts]

    writer = DbKnowledgeWriter(_StubEmbedder())
    doc = NormalizedDoc(text="Dr. Varun Kumar J is a laparoscopic surgeon.",
                        source="kb-test", source_uri=None, metadata={"kind": "text"})
    result = asyncio.run(writer.write(org_id=ORG, doc=doc, vertical="general"))
    assert result.written == 1 and result.skipped == 0

    # re-ingesting the identical text dedupes instead of erroring
    result2 = asyncio.run(writer.write(org_id=ORG, doc=doc, vertical="general"))
    assert result2.written == 0 and result2.skipped == 1

    # the row is actually retrievable through the real search path (query
    # embeddings must be fit down to 1024 too, same as PgKnowledge.search does)
    with db() as s:
        hits = asyncio.run(PgVectorKnowledgeStore(s).search(
            org_id=ORG, embedding=fit_embedding([0.1] * 1536), top_k=5, filters={}))
    assert any("Varun" in h.content for h in hits)
