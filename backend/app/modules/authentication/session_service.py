"""Application sessions: opaque random tokens in HttpOnly cookies, stored as keyed hashes."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.exceptions import AuthenticationError, NotFoundError
from app.core.security import constant_time_equals, generate_token, hash_token
from app.database.models import User, UserSession


class SessionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, user: User, *, gitlab_account_id: uuid.UUID | None, ip: str | None,
                     user_agent: str | None) -> tuple[str, str, UserSession]:
        token, csrf = generate_token(32), generate_token(24)
        now = datetime.now(UTC)
        sess = UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token_hash=hash_token(csrf),
            gitlab_account_id=gitlab_account_id,
            ip_address=ip,
            user_agent=(user_agent or "")[:500],
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(hours=get_settings().session_ttl_hours),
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
        if (now - sess.last_seen_at).total_seconds() > 60:
            sess.last_seen_at = now
            # sliding expiration, capped by TTL from last activity
            sess.expires_at = max(sess.expires_at, now + timedelta(hours=get_settings().session_ttl_hours))
        return sess, user

    async def revoke(self, session_id: uuid.UUID, *, user_id: uuid.UUID) -> None:
        sess = await self.db.get(UserSession, session_id)
        if sess is None or sess.user_id != user_id:
            raise NotFoundError("Session not found.")
        sess.revoked_at = datetime.now(UTC)

    async def revoke_all_for_user(self, user_id: uuid.UUID) -> None:
        await self.db.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )

    async def list_active(self, user_id: uuid.UUID) -> list[UserSession]:
        now = datetime.now(UTC)
        rows = await self.db.execute(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None), UserSession.expires_at > now)
            .order_by(UserSession.last_seen_at.desc())
        )
        return list(rows.scalars())
