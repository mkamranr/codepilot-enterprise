"""General settings, GitLab configuration, execution profiles, policies, users/roles, audit, health."""

import time
import uuid
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.common import OkResponse
from app.core.encryption import get_cipher
from app.core.exceptions import NotFoundError, ValidationError
from app.core.permissions import P
from app.database.models import (
    ConfigVersion,
    EngineeringTask,
    ExecutionProfile,
    GitLabInstance,
    ModelProfile,
    SystemSettings,
    User,
)
from app.database.session import DB_SESSION
from app.dependencies import CurrentUser, client_ip, require_permission
from app.modules.administration.configuration_service import record_config_change, snapshot
from app.modules.administration.health_service import check_health
from app.modules.approvals.policy_engine import POLICY_MODELS, PolicyService
from app.modules.engineering_tasks.lifecycle import RUNNING
from app.modules.execution.command_validator import validate_template
from app.modules.execution.dependency_cache import validate_dependency_path
from app.modules.execution.package_sources import PackageSources, get_package_sources, save_package_sources
from app.modules.gitlab.http import build_http_client
from app.modules.repository_intelligence.settings import (
    IndexingSettings,
    get_indexing_settings,
    save_indexing_settings,
)

router = APIRouter(prefix="/admin", tags=["admin"])
VIEW = Depends(require_permission(P.SETTINGS_VIEW))
MANAGE = Depends(require_permission(P.SETTINGS_MANAGE))


# ------------------------------------------------------------------ general settings
class GeneralSettings(BaseModel):
    application_name: str = Field("CodePilot Enterprise", max_length=200)
    application_url: str | None = None
    organization_name: str = Field("Default Organization", max_length=200)
    default_timezone: str = "UTC"
    default_language: str = "en"
    session_timeout_hours: int = Field(12, ge=1, le=720)
    maximum_concurrent_tasks: int = Field(20, ge=1, le=1000)
    default_execution_mode: str = Field("supervised", pattern="^(assisted|supervised|autonomous)$")
    maintenance_mode: bool = False
    registration_enabled: bool = True
    default_theme: str = Field("light", pattern="^(light|dark)$")


async def _settings_row(db, org_id) -> SystemSettings:
    q = select(SystemSettings).where(SystemSettings.organization_id == org_id)
    row = (await db.execute(q)).scalar_one_or_none()
    if row is None:
        row = SystemSettings(organization_id=org_id, settings={})
        db.add(row)
        await db.flush()
    return row


async def _general(db, org_id) -> dict:
    row = await _settings_row(db, org_id)
    data = GeneralSettings.model_validate(row.settings or {}).model_dump()
    # One value for "default execution mode": the organization workflow policy (spec §13.2 / §13.8).
    data["default_execution_mode"] = (await PolicyService(db).workflow(org_id)).default_execution_mode.value
    return data


@router.get("/settings")
async def get_settings_(current: CurrentUser = VIEW, db: AsyncSession = DB_SESSION):
    return await _general(db, current.org_id)


@router.put("/settings")
async def put_settings(body: GeneralSettings, request: Request, current: CurrentUser = MANAGE,
                       db: AsyncSession = DB_SESSION):
    row = await _settings_row(db, current.org_id)
    # Merge: the same row also stores the access policy and indexing settings.
    row.settings = {**(row.settings or {}), **body.model_dump()}
    row.version += 1
    svc = PolicyService(db)
    if (await svc.workflow(current.org_id)).default_execution_mode.value != body.default_execution_mode:
        wf = await svc.get_raw(current.org_id, "workflow", None)
        policy = await svc.save(current.org_id, "workflow",
                                {**wf, "default_execution_mode": body.default_execution_mode},
                                project_id=None, user_id=current.id)
        await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="workflow_policy",
                                   resource_id=policy.id, action="updated", data=policy.settings,
                                   ip=client_ip(request))
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="system_settings",
                               resource_id=row.id, action="updated", data=body.model_dump(), ip=client_ip(request))
    return await _general(db, current.org_id)


# ------------------------------------------------------------------ GitLab
class GitLabConfigIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    base_url: HttpUrl
    api_url: HttpUrl | None = None
    oauth_client_id: str | None = Field(None, max_length=500)
    oauth_client_secret: str | None = Field(None, description="Write-only; omit to keep")
    oauth_scopes: list[str] = Field(default_factory=lambda: ["api", "read_user"])
    redirect_uri: str | None = None
    api_timeout_seconds: int = Field(30, ge=1, le=600)
    connect_timeout_seconds: int = Field(10, ge=1, le=120)
    ssl_verify: bool = True
    ca_cert_pem: str | None = None
    proxy_url: str | None = None
    enabled: bool = True


ALLOWED_SCOPES = {"api", "read_api", "read_user", "read_repository", "write_repository", "openid", "profile", "email"}


def gitlab_out(i: GitLabInstance | None) -> dict | None:
    if i is None:
        return None
    from app.config import get_settings

    return {"id": str(i.id), "name": i.name, "base_url": i.base_url, "api_url": i.api_url,
            "oauth_client_id": i.oauth_client_id, "oauth_client_secret_set": bool(i.encrypted_client_secret),
            "oauth_scopes": i.oauth_scopes, "redirect_uri": i.redirect_uri,
            "effective_redirect_uri": i.redirect_uri or get_settings().oauth_redirect_uri,
            "api_timeout_seconds": i.api_timeout_seconds, "connect_timeout_seconds": i.connect_timeout_seconds,
            "ssl_verify": i.ssl_verify, "ca_cert_configured": bool(i.ca_cert_pem), "proxy_url": i.proxy_url,
            "enabled": i.enabled, "is_primary": i.is_primary, "last_connection_check": i.last_connection_check}


async def _primary(db, org_id) -> GitLabInstance | None:
    return (await db.execute(select(GitLabInstance).where(GitLabInstance.organization_id == org_id)
                             .order_by(GitLabInstance.is_primary.desc()).limit(1))).scalar_one_or_none()


@router.get("/gitlab")
async def get_gitlab(current: CurrentUser = VIEW, db: AsyncSession = DB_SESSION):
    return gitlab_out(await _primary(db, current.org_id))


@router.put("/gitlab")
async def put_gitlab(body: GitLabConfigIn, request: Request, current: CurrentUser = MANAGE,
                     db: AsyncSession = DB_SESSION):
    if not set(body.oauth_scopes) <= ALLOWED_SCOPES or not body.oauth_scopes:
        raise ValidationError(f"OAuth scopes must be a non-empty subset of {sorted(ALLOWED_SCOPES)}.")
    if body.ca_cert_pem and "BEGIN CERTIFICATE" not in body.ca_cert_pem:
        raise ValidationError("CA certificate must be PEM encoded.")
    inst = await _primary(db, current.org_id)
    if not body.enabled and (inst is None or inst.enabled):
        from app.modules.authentication.local_accounts import local_admin_available

        if not await local_admin_available(db, current.org_id):
            raise ValidationError("Disabling GitLab sign-in would lock everyone out: no local administrator account "
                                  "exists. Set ADMIN_PASSWORD and restart first.", code="lockout_prevented")
    action = "updated"
    if inst is None:
        inst = GitLabInstance(organization_id=current.org_id, is_primary=True)
        db.add(inst)
        action = "created"
    base = str(body.base_url).rstrip("/")
    inst.name, inst.base_url = body.name, base
    inst.api_url = str(body.api_url).rstrip("/") if body.api_url else f"{base}/api/v4"
    inst.oauth_client_id, inst.oauth_scopes = body.oauth_client_id, body.oauth_scopes
    inst.redirect_uri = body.redirect_uri or None
    inst.api_timeout_seconds, inst.connect_timeout_seconds = body.api_timeout_seconds, body.connect_timeout_seconds
    inst.ssl_verify = body.ssl_verify
    inst.ca_cert_pem, inst.proxy_url = body.ca_cert_pem or None, body.proxy_url or None
    inst.enabled = body.enabled
    if body.oauth_client_secret:
        inst.encrypted_client_secret = get_cipher().encrypt(body.oauth_client_secret)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="gitlab_instance",
                               resource_id=inst.id, action=action, data=snapshot(inst), ip=client_ip(request))
    return gitlab_out(inst)


@router.post("/gitlab/test-connection")
async def test_gitlab(current: CurrentUser = MANAGE, db: AsyncSession = DB_SESSION):
    """Connectivity + TLS + OAuth endpoint diagnostics. Never returns secrets."""
    inst = await _primary(db, current.org_id)
    if inst is None:
        raise NotFoundError("GitLab is not configured.")
    checks = []
    async with build_http_client(inst, base_url=inst.base_url) as http:
        for name, path in (("api", f"{inst.api_url}/version"), ("oauth", "/.well-known/openid-configuration")):
            start = time.perf_counter()
            try:
                r = await http.get(path)
                ok = r.status_code in (200, 401) if name == "api" else r.status_code < 400
                checks.append({"check": name, "ok": ok, "status": r.status_code,
                               "latency_ms": int((time.perf_counter() - start) * 1000),
                               "note": "reachable (authentication required)" if r.status_code == 401 else None})
            except httpx.ConnectError as exc:
                checks.append({"check": name, "ok": False, "error": "connect_error",
                               "detail": "TLS verification failed" if "CERTIFICATE" in str(exc).upper() else
                               "Host unreachable"})
            except httpx.HTTPError as exc:
                checks.append({"check": name, "ok": False, "error": type(exc).__name__})
    checks.append({"check": "oauth_configuration",
                   "ok": bool(inst.oauth_client_id and inst.encrypted_client_secret),
                   "note": None if inst.oauth_client_id and inst.encrypted_client_secret
                   else "Client ID and secret are required for user login."})
    result = {"ok": all(c["ok"] for c in checks), "checks": checks, "at": datetime.now(UTC).isoformat()}
    inst.last_connection_check = result
    return result


# ------------------------------------------------------------------ repository indexing
@router.get("/indexing", response_model=IndexingSettings)
async def get_indexing(current: CurrentUser = VIEW, db: AsyncSession = DB_SESSION):
    return await get_indexing_settings(db, current.org_id)


@router.put("/indexing", response_model=IndexingSettings)
async def put_indexing(value: IndexingSettings, request: Request, current: CurrentUser = MANAGE,
                       db: AsyncSession = DB_SESSION):
    if value.embedding_model_profile_id is not None:
        profile = await db.get(ModelProfile, value.embedding_model_profile_id)
        if profile is None or profile.organization_id != current.org_id:
            raise ValidationError("Embedding model profile not found.", code="model_profile_not_found")
    value.exclude_patterns = [p.strip() for p in value.exclude_patterns if p.strip()]
    await save_indexing_settings(db, current.org_id, value)
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="indexing_settings",
                               resource_id=None, action="updated", data=value.model_dump(mode="json"),
                               ip=client_ip(request))
    return value


# ------------------------------------------------------------------ package sources (sandbox dependency step)
@router.get("/package-sources", response_model=PackageSources)
async def get_sources(current: CurrentUser = VIEW, db: AsyncSession = DB_SESSION):
    return await get_package_sources(db, current.org_id)


@router.put("/package-sources", response_model=PackageSources)
async def put_sources(value: PackageSources, request: Request, current: CurrentUser = MANAGE,
                      db: AsyncSession = DB_SESSION):
    if value.enabled and not value.effective_hosts():
        raise ValidationError("Add at least one allowed host or mirror before enabling package sources.")
    await save_package_sources(db, current.org_id, value)
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="package_sources",
                               resource_id=None, action="updated", data=value.model_dump(mode="json"),
                               ip=client_ip(request))
    return value


# ------------------------------------------------------------------ execution profiles
class ExecutionProfileIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    language: str = Field(..., min_length=1, max_length=50)
    image: str = Field(..., min_length=3, max_length=500, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._\-/:@]+$")
    cpu_limit: float = Field(2.0, gt=0, le=64)
    memory_limit_mb: int = Field(2048, ge=128, le=262144)
    pids_limit: int = Field(512, ge=32, le=32768)
    timeout_seconds: int = Field(900, ge=10, le=14400)
    network_policy: str = Field("none", pattern="^(none|bridge)$")
    allowed_commands: list[str] = Field(default_factory=list)
    default_commands: list[dict] = Field(default_factory=list)
    detect_files: list[str] = Field(default_factory=list)
    environment: dict[str, str] = Field(default_factory=dict)
    package_install_policy: str = Field("deny", pattern="^(deny|approval|allow)$")
    dependency_commands: list[dict] = Field(default_factory=list, max_length=20)
    dependency_paths: list[str] = Field(default_factory=list, max_length=20)
    dependency_key_files: list[str] = Field(default_factory=list, max_length=50)
    enabled: bool = True


def profile_out(p: ExecutionProfile) -> dict:
    out = snapshot(p)
    out["id"] = str(p.id)
    return out


async def _validate_profile(db, current, body: ExecutionProfileIn) -> None:
    for t in body.allowed_commands:
        validate_template(t)
    for c in body.default_commands:
        if not isinstance(c.get("command"), str):
            raise ValidationError("Each default command needs a 'command' string.")
        validate_template(c["command"])
    for c in body.dependency_commands:
        if not isinstance(c.get("command"), str):
            raise ValidationError("Each dependency command needs a 'command' string.")
        validate_template(c["command"])
        for k in ("when_exists", "unless_exists"):
            if not isinstance(c.get(k, []), list):
                raise ValidationError(f"'{k}' must be a list of file names.")
    body.dependency_paths = [validate_dependency_path(x) for x in body.dependency_paths]
    if body.dependency_commands and not body.dependency_paths:
        raise ValidationError("Dependency commands need at least one dependency path to cache and reuse "
                              "(for example node_modules or .codepilot/python).")
    sensitive = [k for k in body.environment if any(s in k.upper() for s in ("TOKEN", "SECRET", "PASSWORD", "KEY"))]
    if sensitive:
        raise ValidationError(f"Do not store secrets in execution environment variables: {sensitive}")
    if body.network_policy == "bridge":
        sec = await PolicyService(db).security(current.org_id)
        if sec.network_access_policy == "deny":
            raise ValidationError("Security policy denies network access for sandboxes.")


@router.get("/execution-profiles")
async def list_profiles(current: CurrentUser = VIEW, db: AsyncSession = DB_SESSION):
    rows = (await db.execute(select(ExecutionProfile).where(ExecutionProfile.organization_id == current.org_id)
                             .order_by(ExecutionProfile.name))).scalars()
    return [profile_out(p) for p in rows]


@router.post("/execution-profiles", status_code=201)
async def create_profile(body: ExecutionProfileIn, request: Request, current: CurrentUser = MANAGE,
                         db: AsyncSession = DB_SESSION):
    await _validate_profile(db, current, body)
    p = ExecutionProfile(organization_id=current.org_id, **body.model_dump())
    db.add(p)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="execution_profile",
                               resource_id=p.id, action="created", data=snapshot(p), ip=client_ip(request))
    return profile_out(p)


@router.put("/execution-profiles/{pid}")
async def update_profile(pid: uuid.UUID, body: ExecutionProfileIn, request: Request, current: CurrentUser = MANAGE,
                         db: AsyncSession = DB_SESSION):
    p = await db.get(ExecutionProfile, pid)
    if p is None or p.organization_id != current.org_id:
        raise NotFoundError("Execution profile not found.")
    await _validate_profile(db, current, body)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="execution_profile",
                               resource_id=p.id, action="updated", data=snapshot(p), ip=client_ip(request))
    return profile_out(p)


# ------------------------------------------------------------------ policies
async def _get_policy(kind: str, project_id, current, db):
    svc = PolicyService(db)
    return {"kind": kind, "project_id": str(project_id) if project_id else None,
            "settings": await svc.get_raw(current.org_id, kind, project_id) if project_id else
            (await svc.effective(current.org_id, kind)).model_dump(mode="json"),
            "effective": (await svc.effective(current.org_id, kind, project_id)).model_dump(mode="json"),
            "defaults": POLICY_MODELS[kind]().model_dump(mode="json")}


async def _put_policy(kind: str, settings: dict, project_id, request, current, db):
    row = await PolicyService(db).save(current.org_id, kind, settings, project_id=project_id, user_id=current.id)
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type=f"{kind}_policy",
                               resource_id=row.id, action="updated", data=row.settings, ip=client_ip(request))
    return await _get_policy(kind, project_id, current, db)


@router.get("/workflow-policies")
async def get_workflow_policy(project_id: uuid.UUID | None = None, current: CurrentUser = VIEW,
                              db: AsyncSession = DB_SESSION):
    return await _get_policy("workflow", project_id, current, db)


@router.put("/workflow-policies")
async def put_workflow_policy(settings: dict, request: Request, project_id: uuid.UUID | None = None,
                              current: CurrentUser = MANAGE, db: AsyncSession = DB_SESSION):
    return await _put_policy("workflow", settings, project_id, request, current, db)


@router.get("/security-policies")
async def get_security_policy(project_id: uuid.UUID | None = None, current: CurrentUser = VIEW,
                              db: AsyncSession = DB_SESSION):
    return await _get_policy("security", project_id, current, db)


@router.put("/security-policies")
async def put_security_policy(settings: dict, request: Request, project_id: uuid.UUID | None = None,
                              current: CurrentUser = MANAGE, db: AsyncSession = DB_SESSION):
    return await _put_policy("security", settings, project_id, request, current, db)


# ------------------------------------------------------------------ history, health
@router.get("/config-versions")
async def config_versions(resource_type: str | None = None, resource_id: uuid.UUID | None = None,
                          current: CurrentUser = VIEW, db: AsyncSession = DB_SESSION):
    q = select(ConfigVersion, User.username).outerjoin(User, User.id == ConfigVersion.changed_by).where(
        ConfigVersion.organization_id == current.org_id)
    if resource_type:
        q = q.where(ConfigVersion.resource_type == resource_type)
    if resource_id:
        q = q.where(ConfigVersion.resource_id == resource_id)
    rows = (await db.execute(q.order_by(ConfigVersion.created_at.desc()).limit(100))).all()
    return [{"id": str(c.id), "resource_type": c.resource_type, "resource_id": str(c.resource_id) if c.resource_id
             else None, "action": c.action, "snapshot": c.snapshot, "changed_by": u,
             "created_at": c.created_at.isoformat()} for c, u in rows]


@router.get("/system-health")
async def system_health(request: Request, current: CurrentUser = Depends(require_permission(P.SYSTEM_HEALTH_VIEW)),
                        db: AsyncSession = DB_SESSION):
    report = await check_health(request.app.state.redis, include_optional=True)
    from datetime import timedelta

    stale_before = datetime.now(UTC) - timedelta(minutes=5)
    running = (await db.execute(select(func.count()).select_from(EngineeringTask).where(
        EngineeringTask.organization_id == current.org_id,
        EngineeringTask.status.in_([s.value for s in RUNNING])))).scalar_one()
    stalled = (await db.execute(select(func.count()).select_from(EngineeringTask).where(
        EngineeringTask.organization_id == current.org_id, EngineeringTask.status.in_([s.value for s in RUNNING]),
        EngineeringTask.heartbeat_at < stale_before))).scalar_one()
    failed = (await db.execute(select(func.count()).select_from(EngineeringTask).where(
        EngineeringTask.organization_id == current.org_id, EngineeringTask.status == "failed"))).scalar_one()
    report["workers"] = {"running_tasks": running, "stalled_tasks": stalled, "failed_tasks": failed}
    return report


@router.post("/maintenance/recover-stalled", response_model=OkResponse)
async def recover_stalled(request: Request, current: CurrentUser = MANAGE, db: AsyncSession = DB_SESSION):
    from app.modules.audit.service import record_audit

    await record_audit(db, action="maintenance.recover_stalled", org_id=current.org_id, user_id=current.id,
                       resource_type="system", ip_address=client_ip(request))
    from app.workers.celery_app import celery_app
    from app.workers.dispatcher import CeleryDispatcher  # noqa: F401

    celery_app.send_task("maintenance.recover_stalled", queue="workflows")
    return OkResponse()
