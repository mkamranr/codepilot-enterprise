"""FastAPI dependencies: database session, current user, permission checks, service wiring."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.permissions import P
from app.database.models import User, UserSession
from app.database.session import get_db_session
from app.modules.authentication.session_service import SessionService


@dataclass
class CurrentUser:
    user: User
    session: UserSession
    permissions: frozenset[str]

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def org_id(self) -> uuid.UUID:
        return self.user.organization_id

    def has(self, permission: str | P) -> bool:
        return str(permission) in self.permissions

    def require(self, permission: str | P) -> None:
        if not self.has(permission):
            raise AuthorizationError(f"Missing permission: {permission}", code="permission_denied")


def client_ip(request: Request) -> str | None:
    """Client address for audit records. uvicorn (--proxy-headers) resolves it from the X-Forwarded-For header
    set by our nginx, which overwrites any client-supplied value; the raw header is never trusted here."""
    return request.client.host if request.client else None


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db_session)) -> CurrentUser:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise AuthenticationError()
    csrf_header = request.headers.get("x-csrf-token") if request.method not in {"GET", "HEAD", "OPTIONS"} else None
    sess, user = await SessionService(db).validate(token, csrf_token=csrf_header)
    current = CurrentUser(user=user, session=sess, permissions=frozenset(user.role.permissions or []))
    # Plain ids (not ORM objects) for security-event records written after the request transaction ended.
    request.state.actor = (user.organization_id, user.id)
    return current


def require_permission(*permissions: str | P) -> Callable:
    async def checker(current: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        for p in permissions:
            current.require(p)
        return current

    return checker


def get_dispatcher(request: Request):
    return request.app.state.dispatcher


def get_redis(request: Request):
    return getattr(request.app.state, "redis", None)
