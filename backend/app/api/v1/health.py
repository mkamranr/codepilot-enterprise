"""Health endpoints (spec §21.3). Distinguishes required dependencies from optional integrations."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.modules.administration.health_service import check_health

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
async def metrics() -> Response:
    # Served on the internal network only: nginx proxies /api and /health, not /metrics.
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
