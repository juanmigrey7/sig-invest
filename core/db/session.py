"""Database engine and session helpers (small pool for an 8 GB laptop)."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from core.config import get_settings


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    """Create the SQLAlchemy engine once. Pool is kept small on purpose."""
    return create_engine(
        url or get_settings().database_url,
        pool_size=3,
        max_overflow=2,
        pool_pre_ping=True,
        future=True,
    )


def get_session(url: str | None = None) -> Session:
    """Return a new ORM session bound to the engine."""
    return sessionmaker(bind=get_engine(url), expire_on_commit=False)()


def postgis_version(url: str | None = None) -> str:
    """Return ``PostGIS_Version()`` from the configured database."""
    with get_engine(url).connect() as conn:
        return str(conn.execute(text("SELECT PostGIS_Version()")).scalar_one())
