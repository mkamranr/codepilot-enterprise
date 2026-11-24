"""HTTP middleware: request ids, access logs, CSRF double-submit protection, security headers."""

import logging
import time
import uuid

from prometheus_client import Histogram
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import get_settings
from app.core.logging import request_id_var
from app.core.security import constant_time_equals

log = logging.getLogger("app.access")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# OAuth callback/login are top-level browser navigations (GET) and never need CSRF tokens.
CSRF_EXEMPT_PREFIXES = ("/api/v1/auth/gitlab/",)


# Labelled by route template (not raw path) to keep cardinality bounded.
REQUEST_SECONDS = Histogram("codepilot_http_request_duration_seconds", "HTTP request duration",
                            ["method", "route", "status"])


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        route = request.scope.get("route")
        REQUEST_SECONDS.labels(request.method, getattr(route, "path", "unmatched"), str(response.status_code)).observe(
            time.perf_counter() - start
        )
        response.headers["x-request-id"] = rid
        response.headers.setdefault("x-content-type-options", "nosniff")
        response.headers.setdefault("x-frame-options", "DENY")
        response.headers.setdefault("referrer-policy", "same-origin")
        if not request.url.path.startswith(("/health", "/metrics")):
            log.info(
                "%s %s %s",
                request.method,
                request.url.path,
                response.status_code,
                extra={"duration_ms": round((time.perf_counter() - start) * 1000, 1), "request_id": rid},
            )
        return response


class CSRFMiddleware(BaseHTTPMiddleware):
    """Double-submit cookie check for state-changing requests made with a session cookie.

    The session itself also stores a hash of the CSRF token; ``get_current_user`` verifies that the
    header value belongs to the session (so a cookie planted by a sibling subdomain is not enough).
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        if (
            request.method not in SAFE_METHODS
            and request.url.path.startswith("/api/")
            and not request.url.path.startswith(CSRF_EXEMPT_PREFIXES)
            and request.cookies.get(settings.session_cookie_name)
        ):
            header = request.headers.get("x-csrf-token")
            cookie = request.cookies.get(settings.csrf_cookie_name)
            if not header or not constant_time_equals(header, cookie):
                from app.modules.security.events import record_security_event

                await record_security_event("security.csrf_failed", org_id=None, user_id=None,
                                            ip=request.client.host if request.client else None,
                                            method=request.method, path=request.url.path, code="csrf_failed")
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "csrf_failed", "message": "CSRF validation failed.",
                                       "retryable": False, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ")}},
                )
        return await call_next(request)
