"""Rate limiting.

* ``limiter`` (slowapi) - decorator limits on the sign-in routes, keyed by client address.
* ``rate_limit(limit, scope)`` - FastAPI dependency used for the default API limit (applied to every /api route)
  and for stricter limits on expensive endpoints. Keyed by session (so users behind one proxy address do not share
  a bucket) or by client address for anonymous calls.

Storage is shared Redis when RATE_LIMIT_STORAGE is set (docker-compose sets it), otherwise in-process memory.
A storage outage fails open (logged) rather than taking the API down.
"""

import hashlib
import logging
import os

from fastapi import Depends, Request
from limits import parse
from limits.aio.strategies import FixedWindowRateLimiter
from limits.storage import storage_from_string
from slowapi import Limiter

log = logging.getLogger(__name__)

STORAGE_URI = os.environ.get("RATE_LIMIT_STORAGE", "memory://")
ENABLED = os.environ.get("RATE_LIMIT_ENABLED", "true").lower() == "true"


def remote_address(request: Request) -> str:
    # uvicorn --proxy-headers already resolved the client address set by our nginx.
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=remote_address, storage_uri=STORAGE_URI, default_limits=[], enabled=ENABLED)

_async_storage = None
_strategy: FixedWindowRateLimiter | None = None


def _get_strategy() -> FixedWindowRateLimiter:
    global _async_storage, _strategy
    if _strategy is None:
        if STORAGE_URI.startswith(("redis://", "rediss://")):
            _async_storage = storage_from_string("async+" + STORAGE_URI, implementation="redispy")
        else:
            _async_storage = storage_from_string("async+memory://")
        _strategy = FixedWindowRateLimiter(_async_storage)
    return _strategy


async def reset_storage() -> None:
    if _async_storage is not None:
        await _async_storage.reset()


def rate_limit_key(request: Request) -> str:
    from app.config import get_settings

    token = request.cookies.get(get_settings().session_cookie_name)
    if token:
        return "s:" + hashlib.sha256(token.encode()).hexdigest()[:24]
    return "ip:" + remote_address(request)


def rate_limit(limit: str, scope: str):
    """Dependency enforcing ``limit`` (e.g. "30/minute") per caller for ``scope``."""
    item = parse(limit)

    async def dependency(request: Request) -> None:
        if not ENABLED:
            return
        try:
            allowed = await _get_strategy().hit(item, scope, rate_limit_key(request))
        except Exception:
            log.warning("Rate limit storage unavailable; allowing request", exc_info=True)
            return
        if not allowed:
            from app.core.exceptions import RateLimitedError
            from app.modules.security.events import record_security_event

            org_id, user_id = getattr(request.state, "actor", (None, None))
            await record_security_event(
                "security.rate_limited", org_id=org_id,
                user_id=user_id, ip=remote_address(request), method=request.method,
                path=request.url.path, code="rate_limited", metadata={"scope": scope, "limit": limit})
            raise RateLimitedError(f"Too many requests ({limit}). Please slow down.")

    return Depends(dependency)

