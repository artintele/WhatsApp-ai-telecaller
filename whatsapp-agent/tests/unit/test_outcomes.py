"""Stage 1.1: outcome attribution — recording, idempotency, org-scope, event mapping."""

from __future__ import annotations

from app.billing.outcomes import (
    CONVERSION,
    QUALIFIED_LEAD,
    InMemoryOutcomeRepository,
    Outcome,
    OutcomeEventHandler,
    OutcomeRecorder,
)


def _recorder():
    return OutcomeRecorder(repo=InMemoryOutcomeRepository())


def test_record_is_idempotent_and_org_scoped():
    rec = _recorder()
    first = rec.record(org_id="org-a", type=QUALIFIED_LEAD, source="sales",
                       contact_id="c1", idempotency_key="k1")
    dup = rec.record(org_id="org-a", type=QUALIFIED_LEAD, source="sales",
                     contact_id="c1", idempotency_key="k1")
    assert first is not None and dup is None              # idempotent
    rec.record(org_id="org-b", type=CONVERSION, source="sales", contact_id="c9", idempotency_key="k2")
    assert len(rec.outcomes("org-a")) == 1                # org-scoped
    assert len(rec.outcomes("org-b")) == 1
    assert rec.outcomes("org-a")[0].type == QUALIFIED_LEAD


def test_event_handler_maps_lead_intent_to_qualified_lead():
    rec = _recorder()
    handler = OutcomeEventHandler(rec)
    handler.emit("lead.intent", {"org_id": "org-a", "contact_id": "c1", "product_id": "p1",
                                 "intent_score": 0.9})
    outcomes = rec.outcomes("org-a")
    assert len(outcomes) == 1
    o = outcomes[0]
    assert o.type == QUALIFIED_LEAD and o.source == "sales" and o.contact_id == "c1"
    assert o.detail["product_id"] == "p1"

    # Replaying the same signal is idempotent; unknown events are ignored.
    handler.emit("lead.intent", {"org_id": "org-a", "contact_id": "c1", "product_id": "p1"})
    handler.emit("something.else", {"org_id": "org-a", "contact_id": "c1"})
    assert len(rec.outcomes("org-a")) == 1


def test_db_outcome_repo_inserts_row():
    from app.billing.outcomes import DbOutcomeRepository

    class FakeSession:
        def __init__(self):
            self.added = []
            self.committed = False
            self.closed = False

        def add(self, obj):
            self.added.append(obj)

        def commit(self):
            self.committed = True

        def close(self):
            self.closed = True

    sess = FakeSession()
    repo = DbOutcomeRepository(lambda: sess)
    repo.add(Outcome(id="x", org_id="org-a", type=QUALIFIED_LEAD, source="sales"))
    assert sess.committed and sess.closed and len(sess.added) == 1
    assert sess.added[0].org_id == "org-a" and sess.added[0].type == QUALIFIED_LEAD
