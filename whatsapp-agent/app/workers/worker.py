"""Celery worker/beat entrypoint.

The Celery CLI needs a module-level app object: run with
``celery -A app.workers.worker:celery_app worker`` (and ``... beat`` for the scheduler).
Kept separate from ``celery_app.py`` (a lazy factory) so importing that module still
never requires Celery/settings — unit tests stay Celery-free.
"""

from __future__ import annotations

from app.workers.celery_app import make_celery

celery_app = make_celery()
