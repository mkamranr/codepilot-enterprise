"""Login with GitLab (state + PKCE, code exchange, user sync, session) and local administrator login."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.encryption import get_cipher
from app.core.exceptions import AuthenticationError, ConfigurationError, NotFoundError, ValidationError
from app.core.passwords import hash_password, password_problem, verify_password
from app.core.permissions import DEFAULT_ROLE_FOR_NEW_USERS
from app.core.security import constant_time_equals, generate_token, hash_token, pkce_pair
from app.database.models import GitLabAccount, GitLabInstance, OAuthState, Role, User
from app.modules.audit.service import record_audit
from app.modules.authentication.oauth import GitLabOAuth
from app.modules.authentication.session_service import SessionService
from app.modules.gitlab.client import GitLabClient
from app.modules.gitlab.http import build_http_client

STATE_TTL = timedelta(minutes=10)


@dataclass
class LoginStart:
    authorize_url: str
    state: str


@dataclass
class LoginResult:
    user: User
    session_token: str
    csrf_token: str
    redirect_to: str
    expires_at: datetime | None = None


def _safe_redirect(path: str | None) -> str:
    # Only allow same-origin relative paths to avoid open redirects.
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _instance(self, instance_id: uuid.UUID | None) -> GitLabInstance:
        q = select(GitLabInstance).where(GitLabInstance.enabled.is_(True))
        q = q.where(GitLabInstance.id == instance_id) if instance_id else q.order_by(GitLabInstance.is_primary.desc())
        inst = (await self.db.execute(q.limit(1))).scalar_one_or_none()
        if inst is None:
            raise ConfigurationError("No enabled GitLab instance is configured.", code="gitlab_not_configured")
        return inst

    async def begin_login(self, instance_id: uuid.UUID | None, redirect_to: str | None) -> LoginStart:
        inst = await self._instance(instance_id)
        oauth = GitLabOAuth(inst, get_settings().oauth_redirect_uri)
        state = generate_token(32)
        verifier, challenge = pkce_pair()
        now = datetime.now(UTC)
        self.db.add(OAuthState(
            state_hash=hash_token(state),
            instance_id=inst.id,
            code_verifier_encrypted=get_cipher().encrypt(verifier) or "",
            redirect_to=_safe_redirect(redirect_to),
            created_at=now,
            expires_at=now + STATE_TTL,
        ))
        await self.db.flush()
        return LoginStart(authorize_url=oauth.authorize_url(state, challenge), state=state)

    async def complete_login(self, *, code: str, state: str, state_cookie: str | None, ip: str | None,
                             user_agent: str | None) -> LoginResult:
        # 1. state must match the browser-bound cookie AND an unconsumed, unexpired server-side record
        if not state_cookie or not constant_time_equals(state, state_cookie):
            raise AuthenticationError("Login request could not be verified (state mismatch).",
                                      code="oauth_state_invalid")
        record = (
            await self.db.execute(
                select(OAuthState).where(OAuthState.state_hash == hash_token(state)).with_for_update()
            )
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        if record is None or record.consumed_at is not None or record.expires_at <= now:
            raise AuthenticationError("Login request expired or was already used.", code="oauth_state_invalid")
        record.consumed_at = now

        inst = await self.db.get(GitLabInstance, record.instance_id)
        if inst is None or not inst.enabled:
            raise ConfigurationError("GitLab instance is disabled.")
        oauth = GitLabOAuth(inst, get_settings().oauth_redirect_uri)
        tokens = await oauth.exchange_code(code, get_cipher().decrypt(record.code_verifier_encrypted) or "")

        async with GitLabClient(build_http_client(inst), tokens.access_token) as gl:
            profile = await gl.current_user()
        if profile.get("state") not in (None, "active"):
            raise AuthenticationError("Your GitLab account is not active.", code="gitlab_account_inactive")

        user, account = await self._sync_user(inst, profile, tokens)
        session_token, csrf, sess = await SessionService(self.db).create(
            user, gitlab_account_id=account.id, ip=ip, user_agent=user_agent
        )
        await record_audit(self.db, action="auth.login", org_id=user.organization_id, user_id=user.id,
                           resource_type="session", resource_id=sess.id, ip_address=ip,
                           metadata={"gitlab_instance": inst.name, "gitlab_username": account.gitlab_username})
        return LoginResult(user=user, session_token=session_token, csrf_token=csrf,
                           redirect_to=record.redirect_to or "/", expires_at=sess.expires_at)

    async def _sync_user(self, inst: GitLabInstance, profile: dict, tokens) -> tuple[User, GitLabAccount]:
        cipher = get_cipher()
        now = datetime.now(UTC)
        account = (
            await self.db.execute(
                select(GitLabAccount).where(GitLabAccount.instance_id == inst.id,
                                            GitLabAccount.gitlab_user_id == int(profile["id"]))
            )
        ).scalar_one_or_none()
        if account is not None:
            user = await self.db.get(User, account.user_id)
            if user is None:
                raise NotFoundError("User record missing for GitLab account.")
            if not user.is_active:
                raise AuthenticationError("Your account has been disabled by an administrator.",
                                          code="account_disabled")
        else:
            await self._ensure_registration_open(inst.organization_id, profile["username"])
            user = User(
                organization_id=inst.organization_id,
                username=await self._free_username(inst.organization_id, profile["username"]),
                role_id=(await self._role_for_new_user(inst.organization_id, profile["username"])).id,
            )
            self.db.add(user)
            await self.db.flush()
            account = GitLabAccount(user_id=user.id, instance_id=inst.id, gitlab_user_id=int(profile["id"]),
                                    gitlab_username=profile["username"], connected_at=now, updated_at=now)
            self.db.add(account)
        # identity synchronisation (keep the current name if the GitLab one is taken, e.g. by the local admin)
        if user.username != profile["username"]:
            user.username = await self._free_username(inst.organization_id, profile["username"], keep=user.username)
        user.full_name = profile.get("name")
        user.email = profile.get("email") or profile.get("public_email") or user.email
        user.avatar_url = profile.get("avatar_url")
        user.last_login_at = now
        account.gitlab_username = profile["username"]
        account.access_token_encrypted = cipher.encrypt(tokens.access_token)
        account.refresh_token_encrypted = cipher.encrypt(tokens.refresh_token)
        account.token_expires_at = tokens.expires_at
        account.scopes = tokens.scopes
        account.revoked = False
        account.updated_at = now
        await self.db.flush()
        return user, account

    async def _ensure_registration_open(self, org_id: uuid.UUID, username: str) -> None:
        """With registration disabled (Administration → General) only existing users and bootstrap
        administrators can sign in; first-time GitLab users are refused."""
        from app.database.models import SystemSettings

        row = (await self.db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
               ).scalar_one_or_none()
        if ((row.settings or {}) if row else {}).get("registration_enabled", True):
            return
        admins = {u.strip().lower() for u in get_settings().bootstrap_admin_usernames.split(",") if u.strip()}
        if username.lower() in admins:
            return
        raise AuthenticationError("New accounts are not being accepted. Ask an administrator for access.",
                                  code="registration_closed")

    async def _free_username(self, org_id: uuid.UUID, wanted: str, keep: str | None = None) -> str:
        taken = (await self.db.execute(select(User.id).where(
            User.organization_id == org_id, func.lower(User.username) == wanted.lower()))).first()
        if not taken:
            return wanted
        return keep or f"{wanted}.gitlab"

    async def local_login(self, *, username: str, password: str, ip: str | None,
                          user_agent: str | None, redirect_to: str | None = None) -> LoginResult:
        from app.modules.security.access_policy import get_access_policy
        from app.modules.security.events import count_security_event

        user = (await self.db.execute(select(User).where(
            func.lower(User.username) == username.strip().lower(), User.password_hash.is_not(None))
        )).scalars().first()
        now = datetime.now(UTC)
        policy = await get_access_policy(self.db, user.organization_id) if user else None
        if user is not None and user.locked_until is not None and user.locked_until > now:
            # Same response whatever the password, so a locked account cannot be used to guess it.
            verify_password(password, None)
            count_security_event("auth.login_locked")
            await record_audit(self.db, action="auth.login_failed", org_id=user.organization_id, user_id=user.id,
                               resource_type="session", ip_address=ip, outcome="denied",
                               metadata={"method": "local", "username": username[:100], "reason": "locked"})
            raise AuthenticationError("This account is temporarily locked after repeated failed sign-ins. "
                                      "Try again later or ask an administrator to unlock it.", code="account_locked")
        if not verify_password(password, user.password_hash if user else None) or user is None:
            count_security_event("auth.login_failed")
            meta = {"method": "local", "username": username[:100]}
            if user is not None and policy is not None and policy.lockout_threshold:
                user.failed_login_count = (user.failed_login_count or 0) + 1
                meta["failed_attempts"] = user.failed_login_count
                if user.failed_login_count >= policy.lockout_threshold:
                    user.locked_until = now + timedelta(minutes=policy.lockout_minutes)
                    user.failed_login_count = 0
                    count_security_event("auth.account_locked")
                    await record_audit(self.db, action="security.account_locked", org_id=user.organization_id,
                                       user_id=user.id, resource_type="user", resource_id=user.id, ip_address=ip,
                                       outcome="denied", metadata={"until": user.locked_until.isoformat(),
                                                                   "threshold": policy.lockout_threshold})
            await record_audit(self.db, action="auth.login_failed", org_id=user.organization_id if user else None,
                               user_id=user.id if user else None, resource_type="session", ip_address=ip,
                               outcome="failure", metadata=meta)
            raise AuthenticationError("Invalid username or password.", code="invalid_credentials")
        if not user.is_active:
            await record_audit(self.db, action="auth.login_failed", org_id=user.organization_id, user_id=user.id,
                               resource_type="session", ip_address=ip, outcome="denied",
                               metadata={"method": "local", "username": username[:100], "reason": "disabled"})
            raise AuthenticationError("Your account has been disabled by an administrator.", code="account_disabled")
        user.last_login_at = now
        user.failed_login_count = 0
        user.locked_until = None
        session_token, csrf, sess = await SessionService(self.db).create(
            user, gitlab_account_id=None, ip=ip, user_agent=user_agent, policy=policy)
        await record_audit(self.db, action="auth.login", org_id=user.organization_id, user_id=user.id,
                           resource_type="session", resource_id=sess.id, ip_address=ip, metadata={"method": "local"})
        return LoginResult(user=user, session_token=session_token, csrf_token=csrf,
                           redirect_to=_safe_redirect(redirect_to), expires_at=sess.expires_at)

    async def change_password(self, user: User, *, current_password: str, new_password: str,
                              keep_session_id: uuid.UUID, ip: str | None) -> None:
        if user.password_hash is None:
            raise ValidationError("This account signs in with GitLab and has no password.", code="no_local_password")
        if not verify_password(current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect.", code="invalid_credentials")
        problem = password_problem(new_password, user.username)
        if problem:
            raise ValidationError(problem, code="weak_password")
        user.password_hash = hash_password(new_password)
        # Sign out every other session of this account.
        for sess in await SessionService(self.db).list_active(user.id):
            if sess.id != keep_session_id:
                sess.revoked_at = datetime.now(UTC)
        await record_audit(self.db, action="auth.password_changed", org_id=user.organization_id, user_id=user.id,
                           resource_type="user", resource_id=user.id, ip_address=ip)

    async def _role_for_new_user(self, org_id: uuid.UUID, username: str) -> Role:
        admins = {u.strip().lower() for u in get_settings().bootstrap_admin_usernames.split(",") if u.strip()}
        user_count = (await self.db.execute(
            select(func.count()).select_from(User).where(User.organization_id == org_id))).scalar_one()
        role_name = DEFAULT_ROLE_FOR_NEW_USERS
        if username.lower() in admins or (not admins and user_count == 0):
            role_name = "super_admin"
        role = (await self.db.execute(
            select(Role).where(Role.organization_id == org_id, Role.name == role_name))).scalar_one()
        return role

    async def logout(self, session_id: uuid.UUID, user: User, ip: str | None) -> None:
        await SessionService(self.db).revoke(session_id, user_id=user.id)
        await record_audit(self.db, action="auth.logout", org_id=user.organization_id, user_id=user.id,
                           resource_type="session", resource_id=session_id, ip_address=ip)
