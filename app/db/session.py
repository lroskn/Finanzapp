"""Engine und Session-Factory.

Die Engine wird beim ersten Zugriff gebaut, nicht beim Import — sonst hängt
schon das Importieren des Moduls an einer erreichbaren Datenbank, was Tests
und ``alembic``-Aufrufe unnötig verkompliziert.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_pre_ping=True,  # LXC-Neustarts und DB-Restarts nicht als 500 durchreichen
            future=True,
        )
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(
            bind=get_engine(),
            expire_on_commit=False,  # Objekte bleiben nach commit() lesbar
            autoflush=False,
        )
    return _sessionmaker


async def dispose_engine() -> None:
    """Beim Shutdown aufrufen, damit offene Verbindungen sauber zugehen."""
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI-Dependency. Committet nicht selbst — das machen die Services."""
    async with get_sessionmaker()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
