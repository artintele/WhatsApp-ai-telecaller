"""Stage 0B(2): operator repo enforces org scoping on conversations + contacts."""

from __future__ import annotations

from app.api.mock_data import MockOperatorRepository


def test_reads_are_scoped_to_the_operators_org():
    repo = MockOperatorRepository()
    # The operator's own org (org-demo) sees the seeded data.
    assert repo.list_conversations(org_id="org-demo")
    assert repo.get_conversation("conv1", org_id="org-demo") is not None
    assert repo.list_contacts(org_id="org-demo")
    assert repo.get_contact("c1", org_id="org-demo") is not None

    # A different tenant sees nothing and cannot read org-demo records.
    assert repo.list_conversations(org_id="org-other") == []
    assert repo.get_conversation("conv1", org_id="org-other") is None
    assert repo.list_contacts(org_id="org-other") == []
    assert repo.get_contact("c1", org_id="org-other") is None


def test_remaining_reads_and_analytics_are_scoped():
    repo = MockOperatorRepository()
    for listing in (repo.list_sequences, repo.list_broadcasts, repo.list_templates, repo.list_numbers):
        assert listing(org_id="org-demo")          # owning org sees data
        assert listing(org_id="org-other") == []   # other tenant sees nothing
    assert repo.get_sequence("seq1", org_id="org-other") is None
    assert repo.get_broadcast("b1", org_id="org-other") is None
    assert repo.get_template("t1", org_id="org-other") is None
    assert repo.get_number("n1", org_id="org-other") is None
    assert repo.list_enrollments("seq1", org_id="org-other") == []

    other = repo.analytics_overview(org_id="org-other")
    assert other["totals"]["contacts"] == 0 and other["numbers"]["active"] == 0
    assert repo.analytics_overview(org_id="org-demo")["totals"]["contacts"] >= 1


def test_remaining_mutations_are_scoped():
    repo = MockOperatorRepository()
    assert repo.stop_enrollment("e1", org_id="org-other") is None
    assert repo.pause_broadcast("b1", org_id="org-other") is None
    assert repo.pause_number("n1", org_id="org-other") is None
    # same-org works
    assert repo.pause_number("n1", org_id="org-demo") is not None


async def test_mutations_are_scoped_to_org():
    repo = MockOperatorRepository()
    # Cross-org mutation is rejected.
    assert repo.takeover("conv1", "op", org_id="org-other") is None
    assert await repo.post_reply("conv1", "hi", "op", org_id="org-other") is None
    # Same-org mutation works.
    assert repo.takeover("conv1", "op", org_id="org-demo") is not None
