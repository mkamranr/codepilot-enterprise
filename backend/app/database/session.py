from collections.abc import AsyncIterator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine(url: str | None = None, *, null_pool: bool = False) -> AsyncEngine:
    kwargs: dict = {"pool_pre_ping": True}
    if null_pool:
        kwargs = {"poolclass": NullPool}
    return create_async_engine(url or get_settings().database_url, **kwargs)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


def init_engine(url: str | None = None) -> async_sessionmaker[AsyncSession]:
    global _engine, _session_factory
    _engine = create_engine(url)
    _session_factory = make_session_factory(_engine)
    return _session_factory


def get_engine() -> AsyncEngine:
    if _engine is None:
        init_engine()
    assert _engine is not None
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request; commit on success, rollback on error.

    Declare it as ``db: AsyncSession = DB_SESSION`` (= ``Depends(get_db_session, scope="function")``) so the
    commit happens *before* the
    response is sent. With FastAPI's default ("request") the commit runs after the response, and a client
    that acts on it immediately (OAuth callback, opening a just-created task) can miss the write.
    """
    async with get_session_factory()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# Shared dependency object: commit/rollback before the response is sent (see get_db_session).
DB_SESSION = Depends(get_db_session, scope="function")
