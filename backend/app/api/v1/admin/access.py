"""Users, roles, sessions, sign-in policy, audit log and security monitoring (spec §13.9, §14, §18; Phase 7).

Every change is checked by ``app.modules.security.rbac`` (no privilege escalation, last Super Admin protected)
and recorded in the audit log.
"""

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.common import OkResponse, Page
from app.core.encryption import get_cipher
from app.core.exceptions import ConflictError, NotFoundError
from app.core.permissions import ALL_PERMISSIONS, PERMISSION_INFO, P
from app.database.models import AuditLog, Role, User, UserSession
from app.database.session import get_db_session
from app.dependencies import CurrentUser, client_ip, require_permission
from app.modules.administration.configuration_service import record_config_change
from app.modules.audit.service import record_audit
from app.modules.authentication.session_service import SessionService
from app.modules.security import rbac
from app.modules.security.access_policy import AccessPolicy, get_access_policy, save_access_policy
from app.modules.security.key_rotation import stale_secret_count

router = APIRouter(prefix="/admin", tags=["admin"])
USERS_VIEW = Depends(require_permission(P.USERS_VIEW))
USERS_MANAGE = Depends(require_permission(P.USERS_MANAGE))
AUDIT_VIEW = Depends(require_permission(P.AUDIT_VIEW))
SETTINGS_VIEW = Depends(require_permission(P.SETTINGS_VIEW))
SETTINGS_MANAGE = Depends(require_permission(P.SETTINGS_MANAGE))


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


async def _user(db: AsyncSession, current: CurrentUser, uid: uuid.UUID) -> User:
    u = await db.get(User, uid)
    if u is None or u.organization_id != current.org_id:
        raise NotFoundError("User not found.")
    return u


async def _role(db: AsyncSession, current: CurrentUser, rid: uuid.UUID) -> Role:
    r = await db.get(Role, rid)
    if r is None or r.organization_id != current.org_id:
        raise NotFoundError("Role not found.")
    return r


# ------------------------------------------------------------------ users
def _active_sessions_subq():
    now = datetime.now(UTC)
    return (select(UserSession.user_id, func.count().label("n"))
            .where(UserSession.revoked_at.is_(None), UserSession.expires_at > now)
            .group_by(UserSession.user_id).subquery())


def user_out(u: User, sessions: int = 0) -> dict:
    now = datetime.now(UTC)
    return {"id": str(u.id), "username": u.username, "full_name": u.full_name, "email": u.email,
            "avatar_url": u.avatar_url, "role": u.role.name, "role_display_name": u.role.display_name,
            "is_active": u.is_active, "is_local": u.password_hash is not None,
            "locked_until": _iso(u.locked_until) if u.locked_until and u.locked_until > now else None,
            "active_sessions": sessions, "last_login_at": _iso(u.last_login_at), "created_at": _iso(u.created_at)}


@router.get("/users")
async def list_users(search: str | None = None, role: str | None = None,
                     status: Literal["active", "disabled", "locked"] | None = None,
                     page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=200),
                     current: CurrentUser = USERS_VIEW, db: AsyncSession = Depends(get_db_session)):
    sess = _active_sessions_subq()
    q = (select(User, func.coalesce(sess.c.n, 0)).outerjoin(sess, sess.c.user_id == User.id)
         .where(User.organization_id == current.org_id))
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(User.username.ilike(like), User.full_name.ilike(like), User.email.ilike(like)))
    if role:
        q = q.join(Role, Role.id == User.role_id).where(Role.name == role)
    if status == "active":
        q = q.where(User.is_active.is_(True))
    elif status == "disabled":
        q = q.where(User.is_active.is_(False))
    elif status == "locked":
        q = q.where(User.locked_until > datetime.now(UTC))
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await db.execute(q.order_by(User.username).offset((page - 1) * per_page).limit(per_page))).all()
    return Page(items=[user_out(u, n) for u, n in rows], total=total, page=page, per_page=per_page,
                next_page=page + 1 if page * per_page < total else None)


class UserUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None


@router.put("/users/{uid}")
async def update_user(uid: uuid.UUID, body: UserUpdate, request: Request, current: CurrentUser = USERS_MANAGE,
                      db: AsyncSession = Depends(get_db_session)):
    u = await _user(db, current, uid)
    new_role = None
    if body.role:
        new_role = (await db.execute(select(Role).where(Role.organization_id == current.org_id,
                                                        Role.name == body.role))).scalar_one_or_none()
        if new_role is None:
            raise NotFoundError("Unknown role.", code="unknown_role")
    deactivate = body.is_active is False and u.is_active
    await rbac.ensure_can_manage_user(db, current, u, new_role=new_role, deactivate=deactivate)
    changes: dict = {}
    if new_role is not None and new_role.id != u.role_id:
        changes["role"] = {"from": u.role.name, "to": new_role.name}
        u.role_id = new_role.id
    if body.is_active is not None and body.is_active != u.is_active:
        changes["is_active"] = body.is_active
        u.is_active = body.is_active
        if not body.is_active:
            changes["sessions_revoked"] = await SessionService(db).revoke_all_for_user(u.id)
    if changes:
        await record_audit(db, action="user.updated", org_id=current.org_id, user_id=current.id,
                           resource_type="user", resource_id=u.id, ip_address=client_ip(request),
                           metadata={"username": u.username, **changes})
    await db.flush()
    await db.refresh(u, attribute_names=["role"])
    return user_out(u)


@router.post("/users/{uid}/unlock")
async def unlock_user(uid: uuid.UUID, request: Request, current: CurrentUser = USERS_MANAGE,
                      db: AsyncSession = Depends(get_db_session)):
    u = await _user(db, current, uid)
    await rbac.ensure_can_manage_user(db, current, u, new_role=None, deactivate=False)
    u.locked_until, u.failed_login_count = None, 0
    await record_audit(db, action="user.unlocked", org_id=current.org_id, user_id=current.id, resource_type="user",
                       resource_id=u.id, ip_address=client_ip(request), metadata={"username": u.username})
    return user_out(u)


@router.get("/users/{uid}/sessions")
async def user_sessions(uid: uuid.UUID, current: CurrentUser = USERS_VIEW, db: AsyncSession = Depends(get_db_session)):
    u = await _user(db, current, uid)
    return [{"id": str(s.id), "ip_address": str(s.ip_address) if s.ip_address else None,
             "user_agent": s.user_agent, "method": "gitlab" if s.gitlab_account_id else "local",
             "created_at": _iso(s.created_at), "last_seen_at": _iso(s.last_seen_at), "expires_at": _iso(s.expires_at),
             "current": s.id == current.session.id} for s in await SessionService(db).list_active(u.id)]


@router.delete("/users/{uid}/sessions")
async def revoke_user_sessions(uid: uuid.UUID, request: Request, current: CurrentUser = USERS_MANAGE,
                               db: AsyncSession = Depends(get_db_session)):
    u = await _user(db, current, uid)
    if u.id != current.id:
        await rbac.ensure_can_manage_user(db, current, u, new_role=None, deactivate=False)
    count = await SessionService(db).revoke_all_for_user(
        u.id, except_id=current.session.id if u.id == current.id else None)
    await record_audit(db, action="user.sessions_revoked", org_id=current.org_id, user_id=current.id,
                       resource_type="user", resource_id=u.id, ip_address=client_ip(request),
                       metadata={"username": u.username, "count": count})
    return {"revoked": count}


@router.delete("/users/{uid}/sessions/{sid}", response_model=OkResponse)
async def revoke_user_session(uid: uuid.UUID, sid: uuid.UUID, request: Request, current: CurrentUser = USERS_MANAGE,
                              db: AsyncSession = Depends(get_db_session)):
    u = await _user(db, current, uid)
    if u.id != current.id:
        await rbac.ensure_can_manage_user(db, current, u, new_role=None, deactivate=False)
    await SessionService(db).revoke(sid, user_id=u.id)
    await record_audit(db, action="user.sessions_revoked", org_id=current.org_id, user_id=current.id,
                       resource_type="session", resource_id=sid, ip_address=client_ip(request),
                       metadata={"username": u.username, "count": 1})
    return OkResponse()


# ------------------------------------------------------------------ roles
def role_out(r: Role, current: CurrentUser, users: int) -> dict:
    editable = deletable = True
    reason = None
    try:
        rbac.ensure_can_edit_role(current, r, None)
    except Exception as exc:  # explain in the UI why the role is read-only
        editable, reason = False, getattr(exc, "message", str(exc))
    deletable = editable and not r.is_system
    return {"id": str(r.id), "name": r.name, "display_name": r.display_name, "description": r.description,
            "permissions": sorted(r.permissions or []), "is_system": r.is_system, "user_count": users,
            "editable": editable, "deletable": deletable, "read_only_reason": reason}


@router.get("/roles")
async def list_roles(current: CurrentUser = USERS_VIEW, db: AsyncSession = Depends(get_db_session)):
    counts = dict((await db.execute(select(User.role_id, func.count()).where(
        User.organization_id == current.org_id).group_by(User.role_id))).all())
    rows = (await db.execute(select(Role).where(Role.organization_id == current.org_id)
                             .order_by(Role.is_system.desc(), Role.created_at))).scalars().all()
    return {"permissions": ALL_PERMISSIONS,
            "catalogue": [{"name": str(k), "group": g, "label": label, "description": d, "sensitive": sens}
                          for k, (g, label, d, sens) in PERMISSION_INFO.items()],
            "roles": [role_out(r, current, counts.get(r.id, 0)) for r in rows]}


class RoleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=50)
    display_name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(None, max_length=1000)
    permissions: list[str] = Field(default_factory=list)


class RoleUpdate(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = Field(None, max_length=1000)
    permissions: list[str] | None = None


def _role_snapshot(r: Role) -> dict:
    return {"name": r.name, "display_name": r.display_name, "description": r.description,
            "permissions": sorted(r.permissions or []), "is_system": r.is_system}


@router.post("/roles", status_code=201)
async def create_role(body: RoleCreate, request: Request, current: CurrentUser = USERS_MANAGE,
                      db: AsyncSession = Depends(get_db_session)):
    name = rbac.validate_role_name(body.name)
    rbac.ensure_grantable(current, body.permissions)
    exists = (await db.execute(select(Role.id).where(Role.organization_id == current.org_id,
                                                     Role.name == name))).first()
    if exists:
        raise ConflictError(f"A role with key '{name}' already exists.", code="role_exists")
    r = Role(organization_id=current.org_id, name=name, display_name=body.display_name.strip(),
             description=body.description, permissions=sorted(set(body.permissions)), is_system=False)
    db.add(r)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="role",
                               resource_id=r.id, action="created", data=_role_snapshot(r), ip=client_ip(request))
    return role_out(r, current, 0)


@router.put("/roles/{rid}")
async def update_role(rid: uuid.UUID, body: RoleUpdate, request: Request, current: CurrentUser = USERS_MANAGE,
                      db: AsyncSession = Depends(get_db_session)):
    r = await _role(db, current, rid)
    rbac.ensure_can_edit_role(current, r, body.permissions)
    before = _role_snapshot(r)
    if body.display_name is not None:
        r.display_name = body.display_name.strip()
    if body.description is not None:
        r.description = body.description
    if body.permissions is not None:
        r.permissions = sorted(set(body.permissions))
    await db.flush()
    after = _role_snapshot(r)
    added = sorted(set(after["permissions"]) - set(before["permissions"]))
    removed = sorted(set(before["permissions"]) - set(after["permissions"]))
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="role",
                               resource_id=r.id, action="updated", ip=client_ip(request),
                               data={**after, "permissions_added": added, "permissions_removed": removed})
    users = (await db.execute(select(func.count()).select_from(User).where(User.role_id == r.id))).scalar_one()
    return role_out(r, current, users)


@router.delete("/roles/{rid}", response_model=OkResponse)
async def delete_role(rid: uuid.UUID, request: Request, current: CurrentUser = USERS_MANAGE,
                      db: AsyncSession = Depends(get_db_session)):
    r = await _role(db, current, rid)
    if r.is_system:
        raise ConflictError("Built-in roles cannot be deleted.", code="system_role")
    rbac.ensure_can_edit_role(current, r, None)
    users = (await db.execute(select(func.count()).select_from(User).where(User.role_id == r.id))).scalar_one()
    if users:
        raise ConflictError(f"{users} user(s) still have this role; assign them another role first.",
                            code="role_in_use")
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="role",
                               resource_id=r.id, action="deleted", data=_role_snapshot(r), ip=client_ip(request))
    await db.delete(r)
    return OkResponse()


# ------------------------------------------------------------------ sign-in & session policy
@router.get("/access-policy")
async def get_access(current: CurrentUser = SETTINGS_VIEW, db: AsyncSession = Depends(get_db_session)):
    return {"settings": (await get_access_policy(db, current.org_id)).model_dump(),
            "defaults": AccessPolicy().model_dump()}


@router.put("/access-policy")
async def put_access(body: AccessPolicy, request: Request, current: CurrentUser = SETTINGS_MANAGE,
                     db: AsyncSession = Depends(get_db_session)):
    row = await save_access_policy(db, current.org_id, body)
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="access_policy",
                               resource_id=row.id, action="updated", data=body.model_dump(), ip=client_ip(request))
    return {"settings": body.model_dump(), "defaults": AccessPolicy().model_dump()}


# ------------------------------------------------------------------ audit log
OUTCOMES = Literal["success", "failure", "denied"]


def _audit_query(current: CurrentUser, *, action: str | None, user: str | None, user_id: uuid.UUID | None,
                 resource_type: str | None, resource_id: str | None, outcome: str | None, q: str | None,
                 date_from: datetime | None, date_to: datetime | None) -> Select:
    stmt = select(AuditLog, User.username).outerjoin(User, User.id == AuditLog.user_id).where(
        AuditLog.organization_id == current.org_id)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"{action}%"))
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if user:
        stmt = stmt.where(User.username.ilike(f"%{user}%"))
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditLog.resource_id == resource_id)
    if outcome:
        stmt = stmt.where(AuditLog.outcome == outcome)
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at <= date_to)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(AuditLog.action.ilike(like), AuditLog.resource_id.ilike(like),
                              AuditLog.resource_type.ilike(like), User.username.ilike(like)))
    return stmt


def _audit_row(a: AuditLog, username: str | None) -> dict:
    return {"id": str(a.id), "created_at": a.created_at.isoformat(), "action": a.action, "user": username,
            "outcome": a.outcome, "resource_type": a.resource_type, "resource_id": a.resource_id,
            "ip_address": str(a.ip_address) if a.ip_address else None, "metadata": a.metadata_}


class AuditFilters(BaseModel):
    action: str | None = None
    user: str | None = None
    user_id: uuid.UUID | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    outcome: OUTCOMES | None = None
    q: str | None = Field(None, max_length=200)
    date_from: datetime | None = None
    date_to: datetime | None = None


@router.get("/audit-logs")
async def audit_logs(filters: AuditFilters = Depends(), page: int = Query(1, ge=1),
                     per_page: int = Query(50, ge=1, le=200), current: CurrentUser = AUDIT_VIEW,
                     db: AsyncSession = Depends(get_db_session)):
    stmt = _audit_query(current, **filters.model_dump())
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * per_page)
                             .limit(per_page))).all()
    return Page(items=[_audit_row(a, u) for a, u in rows], total=total, page=page, per_page=per_page,
                next_page=page + 1 if page * per_page < total else None)


EXPORT_LIMIT = 50_000


@router.get("/audit-logs/export")
async def export_audit_logs(request: Request, filters: AuditFilters = Depends(),
                            format: Literal["csv", "json"] = "csv", current: CurrentUser = AUDIT_VIEW,
                            db: AsyncSession = Depends(get_db_session)):
    stmt = _audit_query(current, **filters.model_dump())
    rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).limit(EXPORT_LIMIT))).all()
    items = [_audit_row(a, u) for a, u in rows]
    # The export itself is a sensitive operation.
    await record_audit(db, action="audit.exported", org_id=current.org_id, user_id=current.id,
                       resource_type="audit_log", ip_address=client_ip(request),
                       metadata={"format": format, "rows": len(items),
                                 "filters": filters.model_dump(mode="json", exclude_none=True)})
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    headers = {"content-disposition": f'attachment; filename="codepilot-audit-{stamp}.{format}"',
               "cache-control": "no-store"}
    if format == "json":
        return Response(json.dumps(items, indent=1, default=str), media_type="application/json", headers=headers)
    buf = io.StringIO()
    cols = ["created_at", "action", "outcome", "user", "resource_type", "resource_id", "ip_address", "metadata"]
    w = csv.writer(buf)
    w.writerow(cols)
    for it in items:
        row = [json.dumps(it[c], default=str) if c == "metadata" else (it[c] or "") for c in cols]
        # neutralise spreadsheet formulas (CSV injection)
        w.writerow(["'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in row])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)


# ------------------------------------------------------------------ security overview
@router.get("/security/overview")
async def security_overview(hours: int = Query(24, ge=1, le=720), current: CurrentUser = AUDIT_VIEW,
                            db: AsyncSession = Depends(get_db_session)):
    since = datetime.now(UTC) - timedelta(hours=hours)
    now = datetime.now(UTC)
    base = [AuditLog.organization_id == current.org_id, AuditLog.created_at >= since,
            or_(AuditLog.action == "auth.login_failed", AuditLog.action.like("security.%"))]
    counts = dict((await db.execute(select(AuditLog.action, func.count()).where(*base)
                                    .group_by(AuditLog.action))).all())
    recent = (await db.execute(select(AuditLog, User.username).outerjoin(User, User.id == AuditLog.user_id)
                               .where(*base).order_by(AuditLog.created_at.desc()).limit(25))).all()
    top_ips = (await db.execute(select(AuditLog.ip_address, func.count().label("n")).where(
        *base, AuditLog.ip_address.is_not(None)).group_by(AuditLog.ip_address)
        .order_by(func.count().desc()).limit(5))).all()
    locked = (await db.execute(select(User).where(User.organization_id == current.org_id,
                                                  User.locked_until > now))).scalars().all()
    sessions = (await db.execute(select(func.count()).select_from(UserSession).join(
        User, User.id == UserSession.user_id).where(User.organization_id == current.org_id,
                                                     UserSession.revoked_at.is_(None),
                                                     UserSession.expires_at > now))).scalar_one()
    roles = (await db.execute(select(Role).where(Role.organization_id == current.org_id))).scalars().all()
    admin_roles = [r.id for r in roles if {P.USERS_MANAGE.value, P.SETTINGS_MANAGE.value} & set(r.permissions or [])]
    privileged = (await db.execute(select(User).where(User.organization_id == current.org_id,
                                                      User.is_active.is_(True), User.role_id.in_(admin_roles))
                                   .order_by(User.username))).scalars().all()
    return {
        "window_hours": hours,
        "counts": {
            "failed_logins": counts.get("auth.login_failed", 0),
            "account_lockouts": counts.get("security.account_locked", 0),
            "permission_denied": counts.get("security.permission_denied", 0),
            "csrf_failures": counts.get("security.csrf_failed", 0),
            "rate_limited": counts.get("security.rate_limited", 0),
            "secrets_blocked": counts.get("security.secret_detected", 0),
        },
        "active_sessions": sessions,
        "locked_users": [{"id": str(u.id), "username": u.username, "locked_until": _iso(u.locked_until)}
                         for u in locked],
        "privileged_users": [{"id": str(u.id), "username": u.username, "role": u.role.display_name,
                              "is_local": u.password_hash is not None, "last_login_at": _iso(u.last_login_at)}
                             for u in privileged],
        "top_source_ips": [{"ip_address": str(ip), "events": n} for ip, n in top_ips],
        "recent_events": [_audit_row(a, u) for a, u in recent],
        "encryption": {"primary_key_id": get_cipher().primary_key_id,
                       "secrets_on_retired_keys": await stale_secret_count(db)},
    }
