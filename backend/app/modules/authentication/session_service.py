"""Application sessions: opaque random tokens in HttpOnly cookies, stored as keyed hashes.

Lifetime is governed by the organization's access policy (Administration → Security): an absolute lifetime
from sign-in, an optional idle timeout and an optional cap on concurrent sessions per user.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, NotFoundError
from app.core.security import constant_time_equals, generate_token, hash_token
from app.database.models import User, UserSession
from app.modules.security.access_policy import AccessPolicy, get_access_policy


class SessionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, user: User, *, gitlab_account_id: uuid.UUID | None, ip: str | None,
                     user_agent: str | None, policy: AccessPolicy | None = None) -> tuple[str, str, UserSession]:
        policy = policy or await get_access_policy(self.db, user.organization_id)
        token, csrf = generate_token(32), generate_token(24)
        now = datetime.now(UTC)
        if policy.max_sessions_per_user:
            active = await self.list_active(user.id)
            for old in active[policy.max_sessions_per_user - 1:]:  # newest first: keep room for this one
                old.revoked_at = now
        sess = UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token_hash=hash_token(csrf),
            gitlab_account_id=gitlab_account_id,
            ip_address=ip,
            user_agent=(user_agent or "")[:500],
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(hours=policy.session_lifetime_hours),
        )
        self.db.add(sess)
        await self.db.flush()
        return token, csrf, sess

    async def validate(self, token: str, *, csrf_token: str | None = None) -> tuple[UserSession, User]:
        sess = (
            await self.db.execute(select(UserSession).where(UserSession.token_hash == hash_token(token)))
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        if sess is None or sess.revoked_at is not None or sess.expires_at <= now:
            raise AuthenticationError("Your session has expired. Please sign in again.", code="session_expired")
        if csrf_token is not None and not constant_time_equals(hash_token(csrf_token), sess.csrf_token_hash):
            raise AuthenticationError("CSRF token does not match the session.", code="csrf_failed")
        user = await self.db.get(User, sess.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Account is disabled.", code="account_disabled")
        policy = await get_access_policy(self.db, user.organization_id)
        # A shortened lifetime applies to existing sessions too.
        if sess.created_at + timedelta(hours=policy.session_lifetime_hours) <= now:
            sess.revoked_at = now
            await self.db.commit()
            raise AuthenticationError("Your session has expired. Please sign in again.", code="session_expired")
        if policy.idle_timeout_minutes and now - sess.last_seen_at > timedelta(minutes=policy.idle_timeout_minutes):
            sess.revoked_at = now
            await self.db.commit()
            raise AuthenticationError("You were signed out after a period of inactivity.", code="session_idle")
        if (now - sess.last_seen_at).total_seconds() > 60:
            sess.last_seen_at = now
        return sess, user

    async def revoke(self, session_id: uuid.UUID, *, user_id: uuid.UUID) -> None:
        sess = await self.db.get(UserSession, session_id)
        if sess is None or sess.user_id != user_id:
            raise NotFoundError("Session not found.")
        sess.revoked_at = datetime.now(UTC)

    async def revoke_all_for_user(self, user_id: uuid.UUID, *, except_id: uuid.UUID | None = None) -> int:
        q = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None),
                                      UserSession.expires_at > datetime.now(UTC))
        if except_id is not None:
            q = q.where(UserSession.id != except_id)
        result = await self.db.execute(q.values(revoked_at=datetime.now(UTC)))
        return result.rowcount or 0

    async def list_active(self, user_id: uuid.UUID) -> list[UserSession]:
        now = datetime.now(UTC)
        rows = await self.db.execute(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None), UserSession.expires_at > now)
            .order_by(UserSession.last_seen_at.desc(), UserSession.created_at.desc())
        )
        return list(rows.scalars())
