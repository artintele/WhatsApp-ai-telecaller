"""Stage 0B(2b): structured logging + trace-id contextvars."""

from __future__ import annotations

import structlog

from app.core.logging import configure_logging, get_logger


def test_configure_and_log_does_not_raise():
    configure_logging("INFO")
    log = get_logger("test")
    assert log is not None
    log.info("hello", key="value")  # structured call should not raise


def test_trace_id_binds_and_clears():
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(trace_id="abc123")
    assert structlog.contextvars.get_contextvars().get("trace_id") == "abc123"
    structlog.contextvars.clear_contextvars()
    assert "trace_id" not in structlog.contextvars.get_contextvars()
