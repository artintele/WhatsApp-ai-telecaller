"""Unit tests for the consent store."""

from __future__ import annotations

from datetime import datetime, timezone

from app.services import consent

AT = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_default_contact_not_contactable(contact):
    assert consent.is_contactable(contact) is False


def test_opt_in_records_event_and_makes_contactable(session, contact):
    event = consent.opt_in(session, contact, source="website_form", occurred_at=AT)

    assert consent.is_contactable(contact) is True
    assert contact.is_opted_in is True
    assert contact.opted_in_at == AT
    assert contact.is_unsubscribed is False
    # Append-only ledger row was created with the right shape.
    assert session.added == [event]
    assert event.event_type == "opt_in"
    assert event.legal_basis == "explicit_consent"
    assert event.contact_id == contact.id


def test_stop_suppresses_immediately(session, contact):
    consent.opt_in(session, contact, source="website_form", occurred_at=AT)
    assert consent.is_contactable(contact) is True

    event = consent.handle_stop(session, contact, source_text="STOP", occurred_at=AT)

    # Instant suppression — no flush required.
    assert consent.is_contactable(contact) is False
    assert contact.is_unsubscribed is True
    assert contact.is_opted_in is False
    assert event.event_type == "stop"
    assert event.source == "whatsapp_inbound"
    assert len(session.added) == 2  # opt_in + stop, both retained (append-only)


def test_resubscribe_reenables(session, contact):
    consent.handle_stop(session, contact, occurred_at=AT)
    assert consent.is_contactable(contact) is False

    consent.resubscribe(session, contact, source="whatsapp_inbound", occurred_at=AT)
    assert consent.is_contactable(contact) is True
    assert session.added[-1].event_type == "resubscribe"


def test_dnd_scrub_suppresses(session, contact):
    consent.opt_in(session, contact, source="import", occurred_at=AT)
    consent.dnd_scrub(session, contact, occurred_at=AT)
    assert consent.is_contactable(contact) is False
    assert session.added[-1].event_type == "dnd_scrub"


def test_is_stop_keyword():
    for text in ("STOP", "stop", " Stop ", "unsubscribe", "Opt Out", "बंद", "band karo"):
        assert consent.is_stop_keyword(text) is True
    for text in ("hello", "stop sending? no wait", "", None):
        assert consent.is_stop_keyword(text) is False
