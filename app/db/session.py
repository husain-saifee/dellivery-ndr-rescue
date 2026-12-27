from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base, seed_brands


def _configure_sqlite_engine(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=15000;")
            cursor.execute("PRAGMA foreign_keys=ON;")
        finally:
            cursor.close()


def normalize_database_url(url: str) -> str:
    """Normalize postgres:// and bare postgresql:// URLs to psycopg v3 driver."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def create_engine_and_session(
    database_url: str | None = None,
) -> tuple[Engine, sessionmaker[Session]]:
    url = normalize_database_url(database_url or get_settings().database_url)
    is_sqlite = url.startswith("sqlite")
    kwargs: dict[str, Any] = {}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_recycle"] = 300
        kwargs["connect_args"] = {"connect_timeout": 15}

    engine = create_engine(url, **kwargs)
    if is_sqlite:
        _configure_sqlite_engine(engine)

    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return engine, session_factory


_cached_url: str | None = None
_cached_engine: Engine | None = None
_cached_session_factory: sessionmaker[Session] | None = None


def _ensure_default_engine() -> tuple[Engine, sessionmaker[Session]]:
    global _cached_url, _cached_engine, _cached_session_factory
    current_url = get_settings().database_url
    if _cached_engine is None or _cached_session_factory is None or _cached_url != current_url:
        if _cached_engine is not None:
            _cached_engine.dispose()
        _cached_engine, _cached_session_factory = create_engine_and_session(current_url)
        _cached_url = current_url
    return _cached_engine, _cached_session_factory


def get_engine() -> Engine:
    engine, _ = _ensure_default_engine()
    return engine


def get_session_factory() -> sessionmaker[Session]:
    _, session_factory = _ensure_default_engine()
    return session_factory


def init_db(
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    seed: bool = True,
) -> None:
    if engine is None and session_factory is None:
        engine, session_factory = _ensure_default_engine()
    elif engine is None and session_factory is not None:
        engine = session_factory.kw.get("bind")
    elif engine is not None and session_factory is None:
        session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    assert engine is not None
    Base.metadata.create_all(bind=engine)
    if seed and session_factory is not None:
        with session_factory() as db:
            seed_brands(db)


def get_db() -> Iterator[Session]:
    session_factory = get_session_factory()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
