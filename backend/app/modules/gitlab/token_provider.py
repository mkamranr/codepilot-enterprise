"""Per-user GitLab token access with safe refresh.

Tokens are decrypted only at the point of use and never stored in workflow state or returned to the
browser. GitLab rotates refresh tokens, so refresh happens under a row lock (SELECT ... FOR UPDATE)
in its own short transaction: concurrent API requests / workers never use a stale refresh token.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.core.encryption import get_cipher
from app.core.exceptions import AuthenticationError
from app.database.models import GitLabAccount, GitLabInstance
from app.modules.authentication.oauth import GitLabOAuth

REFRESH_MARGIN = timedelta(minutes=5)


class TokenProvider:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory

    async def get_access_token(self, user_id: uuid.UUID, instance_id: uuid.UUID) -> tuple[str, list[str]]:
        cipher = get_cipher()
        async with self._sf() as db, db.begin():
            account = (
                await db.execute(
                    select(GitLabAccount)
                    .where(GitLabAccount.user_id == user_id, GitLabAccount.instance_id == instance_id,
                           GitLabAccount.revoked.is_(False))
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if account is None or not account.access_token_encrypted:
                raise AuthenticationError("No connected GitLab account. Please sign in with GitLab.",
                                          code="gitlab_account_missing")
            now = datetime.now(UTC)
            if account.token_expires_at and account.token_expires_at - REFRESH_MARGIN <= now:
                if not account.refresh_token_encrypted:
                    raise AuthenticationError("GitLab session expired. Please sign in again.",
                                              code="gitlab_token_expired")
                instance = await db.get(GitLabInstance, instance_id)
                assert instance is not None
                oauth = GitLabOAuth(instance, get_settings().oauth_redirect_uri)
                try:
                    tokens = await oauth.refresh(cipher.decrypt(account.refresh_token_encrypted) or "")
                except AuthenticationError:
                    account.revoked = True
                    raise AuthenticationError("GitLab session expired. Please sign in again.",
                                              code="gitlab_token_expired") from None
                account.access_token_encrypted = cipher.encrypt(tokens.access_token)
                if tokens.refresh_token:
                    account.refresh_token_encrypted = cipher.encrypt(tokens.refresh_token)
                account.token_expires_at = tokens.expires_at
                account.scopes = tokens.scopes or account.scopes
                account.updated_at = now
                return tokens.access_token, list(account.scopes or [])
            token = cipher.decrypt(account.access_token_encrypted) or ""
            return token, list(account.scopes or [])
