import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.common import ApiModel, OkResponse
from app.config import get_settings
from app.core.exceptions import ApplicationError
from app.core.rate_limit import limiter
from app.database.models import GitLabAccount, GitLabInstance, Organization
from app.database.session import get_db_session
from app.dependencies import CurrentUser, client_ip, get_current_user
from app.modules.authentication.local_accounts import local_login_enabled
from app.modules.authentication.service import AuthService, LoginResult
from app.modules.authentication.session_service import SessionService

router = APIRouter(prefix="/auth", tags=["auth"])
STATE_COOKIE = "cp_oauth_state"


class PublicInstance(ApiModel):
    id: uuid.UUID
    name: str
    base_url: str
    is_primary: bool
    oauth_configured: bool


class GitLabAccountInfo(BaseModel):
    instance_id: uuid.UUID
    instance_name: str
    gitlab_username: str
    scopes: list[str]
    token_expires_at: str | None
    connected_at: str


class MeResponse(BaseModel):
    id: uuid.UUID
    username: str
    full_name: str | None
    email: str | None
    avatar_url: str | None
    role: str
    role_display_name: str
    permissions: list[str]
    organization_id: uuid.UUID
    organization_name: str | None = None
    auth_method: str = "gitlab"  # "gitlab" | "local" (how this session signed in)
    has_password: bool = False
    preferences: dict
    gitlab_accounts: list[GitLabAccountInfo]


class SessionInfo(ApiModel):
    id: uuid.UUID
    ip_address: str | None
    user_agent: str | None
    created_at: str
    last_seen_at: str
    expires_at: str
    current: bool = False


@router.get("/instances", response_model=list[PublicInstance])
async def list_login_instances(db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(GitLabInstance).where(GitLabInstance.enabled.is_(True))
                             .order_by(GitLabInstance.is_primary.desc(), GitLabInstance.name))).scalars()
    return [PublicInstance(id=i.id, name=i.name, base_url=i.base_url, is_primary=i.is_primary,
                           oauth_configured=bool(i.oauth_client_id and i.encrypted_client_secret)) for i in rows]


class AuthOptions(BaseModel):
    local_login_enabled: bool
    gitlab_login_enabled: bool


@router.get("/options", response_model=AuthOptions)
async def login_options(db: AsyncSession = Depends(get_db_session)):
    """Which sign-in methods the login page should offer."""
    gitlab = (await db.execute(select(GitLabInstance.id).where(
        GitLabInstance.enabled.is_(True), GitLabInstance.oauth_client_id.is_not(None),
        GitLabInstance.encrypted_client_secret.is_not(None)).limit(1))).first()
    return AuthOptions(local_login_enabled=await local_login_enabled(db), gitlab_login_enabled=gitlab is not None)


def _cookie_kwargs() -> dict:
    s = get_settings()
    return {"secure": s.cookie_secure, "samesite": "lax"}


def _set_session_cookies(resp, result: LoginResult) -> None:
    settings = get_settings()
    max_age = settings.session_ttl_hours * 3600
    if result.expires_at is not None:
        max_age = max(60, int((result.expires_at - datetime.now(UTC)).total_seconds()))
    resp.set_cookie(settings.session_cookie_name, result.session_token, max_age=max_age, httponly=True, path="/",
                    **_cookie_kwargs())
    # Readable by the SPA, echoed back in X-CSRF-Token (double submit).
    resp.set_cookie(settings.csrf_cookie_name, result.csrf_token, max_age=max_age, httponly=False, path="/",
                    **_cookie_kwargs())


class LocalLoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=1024)
    redirect: str | None = None


@router.post("/local/login")
@limiter.limit("10/minute")
async def local_login(request: Request, body: LocalLoginIn, db: AsyncSession = Depends(get_db_session)):
    try:
        result = await AuthService(db).local_login(username=body.username, password=body.password,
                                                   ip=client_ip(request), user_agent=request.headers.get("user-agent"),
                                                   redirect_to=body.redirect)
    except ApplicationError:
        await db.commit()  # keep the failed-login audit record
        raise
    resp = JSONResponse({"ok": True, "redirect_to": result.redirect_to})
    _set_session_cookies(resp, result)
    return resp


class PasswordChangeIn(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=1024)
    new_password: str = Field(..., min_length=1, max_length=1024)


@router.post("/password", response_model=OkResponse)
@limiter.limit("10/minute")
async def change_password(request: Request, body: PasswordChangeIn, current: CurrentUser = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db_session)):
    await AuthService(db).change_password(current.user, current_password=body.current_password,
                                          new_password=body.new_password, keep_session_id=current.session.id,
                                          ip=client_ip(request))
    return OkResponse()


@router.get("/gitlab/login")
@limiter.limit("20/minute")
async def gitlab_login(request: Request, instance_id: uuid.UUID | None = None, redirect: str | None = None,
                       db: AsyncSession = Depends(get_db_session)):
    try:
        start = await AuthService(db).begin_login(instance_id, redirect)
    except ApplicationError as exc:
        return RedirectResponse(f"{get_settings().post_login_url}/login?error={quote(exc.code)}", status_code=302)
    resp = RedirectResponse(start.authorize_url, status_code=302)
    resp.set_cookie(STATE_COOKIE, start.state, max_age=600, httponly=True, path="/api/v1/auth/gitlab",
                    **_cookie_kwargs())
    return resp


@router.get("/gitlab/callback")
@limiter.limit("20/minute")
async def gitlab_callback(request: Request, code: str | None = None, state: str | None = None,
                          error: str | None = None, db: AsyncSession = Depends(get_db_session)):
    settings = get_settings()
    fail_url = f"{settings.post_login_url}/login?error="
    if error or not code or not state:
        resp = RedirectResponse(fail_url + quote(error or "oauth_missing_code"), status_code=302)
        resp.delete_cookie(STATE_COOKIE, path="/api/v1/auth/gitlab")
        return resp
    try:
        result = await AuthService(db).complete_login(
            code=code, state=state, state_cookie=request.cookies.get(STATE_COOKIE),
            ip=client_ip(request), user_agent=request.headers.get("user-agent"),
        )
    except ApplicationError as exc:
        await _audit_oauth_failure(db, exc, client_ip(request))
        await db.commit()  # persist consumed state (and the audit record) even on failure
        resp = RedirectResponse(fail_url + quote(exc.code), status_code=302)
        resp.delete_cookie(STATE_COOKIE, path="/api/v1/auth/gitlab")
        return resp
    resp = RedirectResponse(f"{settings.post_login_url}{result.redirect_to}", status_code=302)
    _set_session_cookies(resp, result)
    resp.delete_cookie(STATE_COOKIE, path="/api/v1/auth/gitlab")
    return resp


async def _audit_oauth_failure(db: AsyncSession, exc: ApplicationError, ip: str | None) -> None:
    from app.modules.audit.service import record_audit
    from app.modules.security.events import count_security_event

    count_security_event("auth.login_failed")
    org_id = (await db.execute(select(Organization.id).where(Organization.slug == "default"))).scalar()
    await record_audit(db, action="auth.login_failed", org_id=org_id, resource_type="session", ip_address=ip,
                       outcome="denied" if exc.code in {"account_disabled", "registration_closed"} else "failure",
                       metadata={"method": "gitlab", "reason": exc.code})


@router.post("/logout", response_model=OkResponse)
async def logout(request: Request, current: CurrentUser = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db_session)):
    await AuthService(db).logout(current.session.id, current.user, client_ip(request))
    resp = JSONResponse({"ok": True})
    s = get_settings()
    resp.delete_cookie(s.session_cookie_name, path="/")
    resp.delete_cookie(s.csrf_cookie_name, path="/")
    return resp


@router.get("/me", response_model=MeResponse)
async def me(current: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(
        select(GitLabAccount, GitLabInstance).join(GitLabInstance, GitLabInstance.id == GitLabAccount.instance_id)
        .where(GitLabAccount.user_id == current.id))).all()
    u = current.user
    org = await db.get(Organization, u.organization_id)
    return MeResponse(
        id=u.id, username=u.username, full_name=u.full_name, email=u.email, avatar_url=u.avatar_url,
        role=u.role.name, role_display_name=u.role.display_name, permissions=sorted(current.permissions),
        organization_id=u.organization_id, organization_name=org.name if org else None,
        auth_method="gitlab" if current.session.gitlab_account_id else ("local" if u.password_hash else "gitlab"),
        has_password=u.password_hash is not None,
        preferences=u.preferences or {},
        gitlab_accounts=[GitLabAccountInfo(
            instance_id=i.id, instance_name=i.name, gitlab_username=a.gitlab_username, scopes=a.scopes or [],
            token_expires_at=a.token_expires_at.isoformat() if a.token_expires_at else None,
            connected_at=a.connected_at.isoformat()) for a, i in rows],
    )


class PreferencesUpdate(BaseModel):
    theme: str | None = None
    sidebar_collapsed: bool | None = None


@router.put("/me/preferences", response_model=OkResponse)
async def update_preferences(body: PreferencesUpdate, current: CurrentUser = Depends(get_current_user)):
    prefs = dict(current.user.preferences or {})
    prefs.update(body.model_dump(exclude_none=True))
    current.user.preferences = prefs
    return OkResponse()


@router.get("/sessions", response_model=list[SessionInfo])
async def sessions(current: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db_session)):
    items = await SessionService(db).list_active(current.id)
    return [SessionInfo(id=s.id, ip_address=str(s.ip_address) if s.ip_address else None, user_agent=s.user_agent,
                        created_at=s.created_at.isoformat(), last_seen_at=s.last_seen_at.isoformat(),
                        expires_at=s.expires_at.isoformat(), current=s.id == current.session.id) for s in items]


@router.delete("/sessions/{session_id}", response_model=OkResponse)
async def revoke_session(session_id: uuid.UUID, request: Request, current: CurrentUser = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db_session)):
    await AuthService(db).logout(session_id, current.user, client_ip(request))
    return OkResponse()



@router.post("/sessions/revoke-others")
async def revoke_other_sessions(request: Request, current: CurrentUser = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db_session)):
    from app.modules.audit.service import record_audit

    count = await SessionService(db).revoke_all_for_user(current.id, except_id=current.session.id)
    await record_audit(db, action="auth.sessions_revoked", org_id=current.org_id, user_id=current.id,
                       resource_type="user", resource_id=current.id, ip_address=client_ip(request),
                       metadata={"scope": "other_sessions", "count": count})
    return {"revoked": count}
