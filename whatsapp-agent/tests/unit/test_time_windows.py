"""Unit tests for the 24h session-window + send-hours helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.utils import time_windows as tw

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_window_expiry_is_inbound_plus_24h():
    assert tw.window_expiry(T0) == T0 + timedelta(hours=24)


def test_window_open_within_24h():
    expiry = tw.window_expiry(T0)
    assert tw.is_window_open(expiry, now=T0 + timedelta(hours=23, minutes=59)) is True


def test_window_closed_at_and_after_24h():
    expiry = tw.window_expiry(T0)
    # Exactly at expiry: closed (strict <).
    assert tw.is_window_open(expiry, now=expiry) is False
    # After 24h: closed.
    assert tw.is_window_open(expiry, now=T0 + timedelta(hours=24, seconds=1)) is False


def test_window_never_opened_is_closed():
    assert tw.is_window_open(None, now=T0) is False


def test_seconds_until_expiry():
    expiry = tw.window_expiry(T0)
    assert tw.seconds_until_expiry(expiry, now=T0) == 24 * 3600
    assert tw.seconds_until_expiry(expiry, now=expiry + timedelta(hours=1)) == 0.0
    assert tw.seconds_until_expiry(None, now=T0) == 0.0


def test_send_hours_window():
    assert tw.is_within_send_hours(T0.replace(hour=8)) is True
    assert tw.is_within_send_hours(T0.replace(hour=20)) is True
    assert tw.is_within_send_hours(T0.replace(hour=21)) is False  # end is exclusive
    assert tw.is_within_send_hours(T0.replace(hour=7)) is False
