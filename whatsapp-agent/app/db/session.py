"""SQLAlchemy engine/session factory (reads DATABASE_URL from settings).

Lazily builds a singleton engine + sessionmaker so importing this module never
connects (keeps the unit suite offline). ``get_session`` is a FastAPI dependency;
``session_scope`` is a context manager for scripts/workers.

Phase: 5 (Stage 0A).
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

_engine = None
_SessionLocal = None


def _init() -> None:
    global _engine, _SessionLocal
    if _SessionLocal is not None:
        return
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.config import get_settings

    _engine = create_engine(get_settings().database_url, pool_pre_ping=True, future=True)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)


def get_engine() -> Any:
    _init()
    return _engine


def session_factory() -> Any:
    _init()
    return _SessionLocal


@contextmanager
def session_scope() -> Iterator[Any]:
    """Transactional scope: commit on success, rollback on error, always close."""
    session = session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Any]:
    """FastAPI dependency: a session per request."""
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()
