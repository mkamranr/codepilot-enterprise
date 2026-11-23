"""Per-job async runtime for Celery workers: fresh engine (NullPool) and Redis per ``asyncio.run``."""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from typing import TypeVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.core.events import EventBus, create_redis
from app.database.session import create_engine, make_session_factory
from app.modules.engineering_tasks.events import set_event_bus

T = TypeVar("T")


def run_job(fn: Callable[[async_sessionmaker[AsyncSession]], Awaitable[T]]) -> T:
    async def main() -> T:
        settings = get_settings()
        engine = create_engine(null_pool=True)
        redis = create_redis(settings.redis_url)
        set_event_bus(EventBus(redis))
        try:
            return await fn(make_session_factory(engine))
        finally:
            await asyncio.sleep(0.05)  # let after-commit notifications flush
            set_event_bus(None)
            await redis.aclose()
            await engine.dispose()

    # psycopg's async mode (LangGraph checkpointer) cannot run on Windows' default Proactor loop (local dev only).
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    return asyncio.run(main(), loop_factory=loop_factory)
