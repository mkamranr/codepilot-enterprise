"""Security monitoring (spec §18): counters for Prometheus and audit records for denied requests.

Denied requests (403 permission/CSRF, 429 rate limit) end the request with an error, so the request's own
database transaction is rolled back; their audit records are written in a separate short transaction.
A small in-process de-duplication window stops a client hammering one endpoint from flooding the audit log.
"""

import logging
import time
import uuid

from prometheus_client import Counter

log = logging.getLogger(__name__)

SECURITY_EVENTS = Counter("codepilot_security_events_total", "Security-relevant events", ["event"])
# Start known series at 0 so the first event after a restart shows up in rate()/increase().
for _event in ("auth.login_failed", "auth.login_locked", "auth.account_locked", "security.permission_denied",
               "security.csrf_failed", "security.rate_limited"):
    SECURITY_EVENTS.labels(_event)

_DEDUP_SECONDS = 30.0
_recent: dict[tuple, float] = {}


def count_security_event(event: str) -> None:
    SECURITY_EVENTS.labels(event).inc()


def _should_record(key: tuple) -> bool:
    now = time.monotonic()
    if len(_recent) > 5000:
        for k, t in list(_recent.items()):
            if now - t > _DEDUP_SECONDS:
                _recent.pop(k, None)
    last = _recent.get(key)
    if last is not None and now - last < _DEDUP_SECONDS:
        return False
    _recent[key] = now
    return True


def reset_dedup() -> None:
    _recent.clear()


async def record_security_event(action: str, *, org_id: uuid.UUID | None, user_id: uuid.UUID | None,
                                ip: str | None, method: str, path: str, code: str,
                                metadata: dict | None = None) -> None:
    """Count the event and persist an audit record (outcome "denied") outside the request transaction."""
    count_security_event(action)
    if not _should_record((action, user_id or ip, method, path)):
        return
    from app.database.session import get_session_factory
    from app.modules.audit.service import record_audit

    if org_id is None:
        org_id = await _default_org()
    try:
        async with get_session_factory()() as db:
            await record_audit(db, action=action, org_id=org_id, user_id=user_id, resource_type="request",
                               resource_id=f"{method} {path}"[:100], ip_address=ip, outcome="denied",
                               metadata={"code": code, "method": method, "path": path, **(metadata or {})})
            await db.commit()
    except Exception:  # monitoring must never break the response
        log.warning("Could not record security event %s", action, exc_info=True)


async def _default_org() -> uuid.UUID | None:
    from sqlalchemy import select

    from app.database.models import Organization
    from app.database.session import get_session_factory

    try:
        async with get_session_factory()() as db:
            return (await db.execute(select(Organization.id).where(Organization.slug == "default"))).scalar()
    except Exception:
        return None
