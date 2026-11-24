"""Helpers for the security suite: users of any role (any organization) with a ready authenticated client."""

import uuid
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.core.permissions import DEFAULT_ROLES
from app.database.models import Organization, Role, User
from app.modules.authentication.session_service import SessionService
from app.modules.security.events import reset_dedup


@pytest.fixture(autouse=True)
def _fresh_security_state():
    reset_dedup()
    yield
    reset_dedup()


async def default_org(session_factory) -> Organization:
    async with session_factory() as db:
        return (await db.execute(select(Organization).where(Organization.slug == "default"))).scalar_one()


async def make_user(session_factory, username: str, role: str = "developer", *, org_id: uuid.UUID | None = None,
                    active: bool = True) -> User:
    async with session_factory() as db:
        if org_id is None:
            org_id = (await default_org(session_factory)).id
        r = (await db.execute(select(Role).where(Role.organization_id == org_id, Role.name == role))).scalar_one()
        u = User(organization_id=org_id, username=username, full_name=username.title(), email=f"{username}@corp.test",
                 role_id=r.id, is_active=active)
        db.add(u)
        await db.commit()
        return u


async def make_org(session_factory, slug: str) -> Organization:
    async with session_factory() as db:
        org = Organization(name=slug.title(), slug=slug)
        db.add(org)
        await db.flush()
        for name, spec in DEFAULT_ROLES.items():
            db.add(Role(organization_id=org.id, name=name, display_name=spec["display_name"],
                        permissions=spec["permissions"], is_system=True))
        await db.commit()
        return org


async def open_session(app, session_factory, user: User, *, ip: str = "10.0.0.5",
                       user_agent: str = "pytest") -> httpx.AsyncClient:
    async with session_factory() as db:
        u = await db.get(User, user.id)
        token, csrf, _ = await SessionService(db).create(u, gitlab_account_id=None, ip=ip, user_agent=user_agent)
        await db.commit()
    s = get_settings()
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
    client.cookies.set(s.session_cookie_name, token)
    client.cookies.set(s.csrf_cookie_name, csrf)
    client.headers["x-csrf-token"] = csrf
    return client


@pytest.fixture
async def as_user(app, session_factory) -> AsyncIterator[Callable]:
    """``client = await as_user("alice", "admin")`` - creates the user and returns an authenticated client."""
    clients: list[httpx.AsyncClient] = []

    async def factory(username: str, role: str = "developer", **kw) -> httpx.AsyncClient:
        user = await make_user(session_factory, username, role, **kw)
        c = await open_session(app, session_factory, user)
        c.user = user  # type: ignore[attr-defined]
        clients.append(c)
        return c

    yield factory
    for c in clients:
        await c.aclose()
