"""Dependency health checks. Required: database, redis. Optional: qdrant, GitLab, AI providers."""

import asyncio
import logging
import time
from typing import Any

import httpx
from sqlalchemy import select, text

from app.config import get_settings
from app.database.models import AIProvider, GitLabInstance
from app.database.session import get_session_factory

log = logging.getLogger(__name__)


async def _timed(name: str, coro) -> dict[str, Any]:
    start = time.perf_counter()
    try:
        detail = await asyncio.wait_for(coro, timeout=5)
        return {"name": name, "status": "ok", "latency_ms": round((time.perf_counter() - start) * 1000, 1),
                **(detail or {})}
    except Exception as exc:
        return {"name": name, "status": "down", "error": type(exc).__name__,
                "latency_ms": round((time.perf_counter() - start) * 1000, 1)}


async def _db() -> dict:
    async with get_session_factory()() as db:
        await db.execute(text("SELECT 1"))
    return {}


async def _redis(redis) -> dict:
    if redis is None:
        raise RuntimeError("not configured")
    await redis.ping()
    return {}


async def _qdrant() -> dict:
    async with httpx.AsyncClient(timeout=3) as c:
        r = await c.get(get_settings().qdrant_url.rstrip("/") + "/readyz")
        r.raise_for_status()
    return {}


async def _configured_integrations() -> list[dict]:
    async with get_session_factory()() as db:
        gitlab = (await db.execute(select(GitLabInstance))).scalars().all()
        providers = (await db.execute(select(AIProvider))).scalars().all()
    out = []
    for g in gitlab:
        out.append({"name": f"gitlab:{g.name}", "status": "configured" if g.enabled else "disabled",
                    "last_check": g.last_connection_check})
    for p in providers:
        out.append({"name": f"ai:{p.name}", "status": "configured" if p.enabled else "disabled",
                    "last_check": p.last_connection_check})
    return out


async def check_health(redis, *, include_optional: bool) -> dict[str, Any]:
    required = await asyncio.gather(_timed("database", _db()), _timed("redis", _redis(redis)))
    status = "ok" if all(c["status"] == "ok" for c in required) else "down"
    report: dict[str, Any] = {"status": status, "required": list(required)}
    if include_optional:
        optional = [await _timed("qdrant", _qdrant())]
        try:
            optional.extend(await _configured_integrations())
        except Exception as exc:
            log.warning("Integration health check failed: %s", type(exc).__name__)
        report["optional"] = optional
        if status == "ok" and any(o["status"] == "down" for o in optional):
            report["status"] = "degraded"
    return report
