"""FastAPI application factory."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app.api.router import api_router
from app.api.v1.health import router as health_router
from app.config import get_settings
from app.core.events import EventBus, create_redis
from app.core.exceptions import ApplicationError
from app.core.logging import configure_logging, request_id_var
from app.core.middleware import CSRFMiddleware, RequestContextMiddleware
from app.core.rate_limit import limiter
from app.database.session import dispose_engine, get_session_factory, init_engine
from app.modules.administration.seeding import ensure_bootstrap
from app.modules.engineering_tasks.events import set_event_bus

log = logging.getLogger(__name__)


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    from datetime import UTC, datetime

    body = {"code": code, "message": message, "retryable": False,
            "timestamp": datetime.now(UTC).isoformat(), "request_id": request_id_var.get(), **extra}
    return JSONResponse(status_code=status, content={"error": body})


async def _security_event(request: Request, action: str, code: str, metadata: dict | None = None) -> None:
    from app.modules.security.events import record_security_event

    org_id, user_id = getattr(request.state, "actor", (None, None))
    await record_security_event(action, org_id=org_id,
                                user_id=user_id,
                                ip=request.client.host if request.client else None, method=request.method,
                                path=request.url.path, code=code, metadata=metadata)


def create_app(*, dispatcher=None, redis=None, run_bootstrap: bool = True) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_engine()
        if run_bootstrap:
            async with get_session_factory()() as db:
                await ensure_bootstrap(db)
                await db.commit()
        if app.state.redis is None and redis is None:
            app.state.redis = create_redis(settings.redis_url)
        app.state.event_bus = EventBus(app.state.redis)
        set_event_bus(app.state.event_bus)
        if app.state.dispatcher is None:
            from app.workers.dispatcher import CeleryDispatcher

            app.state.dispatcher = CeleryDispatcher()
        metrics_task = None
        if settings.metrics_refresh_seconds > 0:
            import asyncio

            from app.modules.administration.metrics_service import metrics_loop

            metrics_task = asyncio.create_task(metrics_loop(app, settings.metrics_refresh_seconds))
        log.info("Application started", extra={"env": settings.app_env})
        yield
        if metrics_task is not None:
            metrics_task.cancel()
        await dispose_engine()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.dispatcher = dispatcher
    app.state.redis = redis
    app.state.limiter = limiter

    app.add_middleware(CSRFMiddleware)
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(ApplicationError)
    async def app_error_handler(request: Request, exc: ApplicationError):
        if exc.status_code >= 500:
            log.error("ApplicationError %s: %s", exc.code, exc.message, extra={"details": exc.details})
        if exc.status_code == 403 or exc.code == "csrf_failed":
            await _security_event(request, "security.csrf_failed" if exc.code == "csrf_failed"
                                  else "security.permission_denied", exc.code)
        include = False
        body = exc.to_dict(include_details=include)
        body["request_id"] = request_id_var.get()
        return JSONResponse(status_code=exc.status_code, content={"error": body})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return _error(422, "validation_error", "Request validation failed.", details={"errors": errors})

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
        await _security_event(request, "security.rate_limited", "rate_limited", {"limit": str(exc.detail)})
        return _error(429, "rate_limited", "Too many requests. Please slow down.")

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error")
        return _error(500, "internal_error", "An unexpected error occurred.")

    app.include_router(health_router)
    app.include_router(api_router, prefix="/api/v1")
    return app
