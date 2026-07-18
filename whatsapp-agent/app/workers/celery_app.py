"""Celery application factory (broker/result backend = REDIS_URL).

Built lazily via ``make_celery`` so importing this module never requires Celery or
settings to be present (keeps unit tests Celery-free). The worker entrypoint calls
``make_celery`` and registers tasks.

Phase: 1.
"""

from __future__ import annotations

from typing import Any


def make_celery(settings: Any | None = None) -> Any:
    from celery import Celery

    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()

    app = Celery(
        "wa_sales_agent",
        broker=settings.redis_url,
        backend=settings.redis_url,
    )
    app.conf.update(
        task_acks_late=True,
        task_default_queue="default",
        timezone="UTC",
        enable_utc=True,
        beat_schedule={
            "poll-quality": {
                "task": "quality.poll",
                "schedule": float(settings.quality_poll_interval_seconds),
            },
            **({"dispatch-sends": {
                "task": "sends.dispatch",
                "schedule": float(settings.send_poll_interval_seconds),
            }} if settings.send_scheduler == "celery" else {}),
        },
    )

    from app.workers.tasks import (
        register_quality_poller,
        register_reminder_task,
        register_send_dispatcher,
        register_sequence_step_task,
    )

    register_reminder_task(app)
    register_quality_poller(app)
    register_sequence_step_task(app)
    register_send_dispatcher(app)
    return app
