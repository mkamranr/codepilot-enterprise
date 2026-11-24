"""Health endpoints (spec §21.3). Distinguishes required dependencies from optional integrations."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.modules.administration import metrics_service  # noqa: F401 - registers the operational gauges
from app.modules.administration.health_service import check_health
from app.modules.security import events  # noqa: F401 - registers the security counters

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict:
    return {"status": "alive"}


@router.get("/health/ready")
async def ready(request: Request):
    report = await check_health(request.app.state.redis, include_optional=False)
    return JSONResponse(status_code=200 if report["status"] == "ok" else 503, content=report)


@router.get("/health")
async def health(request: Request):
    report = await check_health(request.app.state.redis, include_optional=True)
    return JSONResponse(status_code=200 if report["status"] != "down" else 503, content=report)


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    # nginx does not proxy /metrics; when METRICS_TOKEN is set the scraper must also send it as a bearer token.
    from app.config import get_settings
    from app.core.security import constant_time_equals

    token = get_settings().metrics_token
    if token:
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not given or not constant_time_equals(given, token):
            return JSONResponse(status_code=401, content={"error": {"code": "unauthorized",
                                                                    "message": "Metrics token required."}})
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
