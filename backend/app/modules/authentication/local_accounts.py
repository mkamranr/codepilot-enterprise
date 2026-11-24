"""Local administrator account: lets an admin sign in before (or without) GitLab OAuth being configured.

A local account has no GitLab identity, so it can administer the platform but cannot act on GitLab: every GitLab
operation still requires the user's own OAuth token (per-user GitLab OAuth, no shared token).
"""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.passwords import hash_password
from app.database.models import Role, User

log = logging.getLogger(__name__)
ADMIN_ROLE = "super_admin"


async def ensure_local_admin(db: AsyncSession, org_id: uuid.UUID, username: str, password: str, *,
                             reset_password: bool = False) -> User | None:
    """Create the local admin if missing. Never overwrites an existing password unless ``reset_password``."""
    username = username.strip()
    if not username or not password:
        return None
    user = (await db.execute(select(User).where(User.organization_id == org_id,
                                                func.lower(User.username) == username.lower()))).scalar_one_or_none()
    role = (await db.execute(select(Role).where(Role.organization_id == org_id,
                                                Role.name == ADMIN_ROLE))).scalar_one()
    if user is None:
        user = User(organization_id=org_id, username=username, full_name="Administrator", role_id=role.id,
                    password_hash=hash_password(password), is_active=True)
        db.add(user)
        await db.flush()
        log.info("Created local administrator account", extra={"username": username})
        return user
    if user.password_hash is None and not reset_password:
        # The name belongs to a GitLab-synced user; don't silently turn it into a password account.
        log.warning("ADMIN_USERNAME matches an existing GitLab user; local admin not created",
                    extra={"username": username})
        return None
    if reset_password:
        user.password_hash = hash_password(password)
        user.role_id = role.id
        user.is_active = True
        await db.flush()
    return user


async def local_admin_available(db: AsyncSession, org_id: uuid.UUID | None = None) -> bool:
    """True when at least one active Super Admin can sign in with a password (lockout guard)."""
    q = (select(func.count()).select_from(User).join(Role, Role.id == User.role_id)
         .where(User.password_hash.is_not(None), User.is_active.is_(True), Role.name == ADMIN_ROLE))
    if org_id is not None:
        q = q.where(User.organization_id == org_id)
    return (await db.execute(q)).scalar_one() > 0


async def local_login_enabled(db: AsyncSession) -> bool:
    q = select(func.count()).select_from(User).where(User.password_hash.is_not(None), User.is_active.is_(True))
    return (await db.execute(q)).scalar_one() > 0
