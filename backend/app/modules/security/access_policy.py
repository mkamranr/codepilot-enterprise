"""Session and sign-in policy (spec §18): absolute lifetime, idle timeout, concurrent sessions, lockout.

Stored in ``system_settings.settings["access"]`` per organization, edited in Administration → Security.
"""

import uuid

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.models import SystemSettings

KEY = "access"


def _default_lifetime() -> int:
    return get_settings().session_ttl_hours


class AccessPolicy(BaseModel):
    session_lifetime_hours: int = Field(default_factory=_default_lifetime, ge=1, le=720,
                                        description="Absolute session lifetime; users sign in again afterwards.")
    idle_timeout_minutes: int = Field(0, ge=0, le=10080, description="0 = no idle timeout.")
    max_sessions_per_user: int = Field(0, ge=0, le=100, description="0 = unlimited; oldest sessions are ended.")
    lockout_threshold: int = Field(5, ge=0, le=100,
                                   description="Failed password sign-ins before the account is locked; 0 = off.")
    lockout_minutes: int = Field(15, ge=1, le=10080)


async def _row(db: AsyncSession, org_id: uuid.UUID) -> SystemSettings | None:
    return (await db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
            ).scalar_one_or_none()


async def get_access_policy(db: AsyncSession, org_id: uuid.UUID) -> AccessPolicy:
    row = await _row(db, org_id)
    settings = (row.settings or {}) if row else {}
    data = dict(settings.get(KEY) or {})
    # The session lifetime is the General setting "Session timeout" (spec §13.2); one value, two screens.
    if settings.get("session_timeout_hours"):
        data["session_lifetime_hours"] = settings["session_timeout_hours"]
    return AccessPolicy.model_validate(data)


async def save_access_policy(db: AsyncSession, org_id: uuid.UUID, policy: AccessPolicy) -> SystemSettings:
    row = await _row(db, org_id)
    if row is None:
        row = SystemSettings(organization_id=org_id, settings={})
        db.add(row)
    data = policy.model_dump()
    lifetime = data.pop("session_lifetime_hours")
    row.settings = {**(row.settings or {}), KEY: data, "session_timeout_hours": lifetime}
    row.version = (row.version or 0) + 1
    await db.flush()
    return row
