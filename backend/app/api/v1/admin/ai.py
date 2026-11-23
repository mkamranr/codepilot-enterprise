"""AI providers, model profiles, agent configuration and prompt versions."""

import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.common import OkResponse
from app.core.encryption import get_cipher
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.permissions import P
from app.database.models import AgentConfiguration, AIProvider, ModelProfile, PromptVersion, User
from app.database.session import get_db_session
from app.dependencies import CurrentUser, client_ip, require_permission
from app.modules.administration.configuration_service import record_config_change, snapshot
from app.modules.ai_providers.model_registry import provider_spec
from app.modules.ai_providers.openai_compatible import OpenAICompatibleClient

router = APIRouter(prefix="/admin", tags=["admin:ai"])
VIEW = Depends(require_permission(P.SETTINGS_VIEW))
MANAGE = Depends(require_permission(P.SETTINGS_MANAGE))


# ------------------------------------------------------------------ providers
class ProviderIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    provider_type: str = Field("openai_compatible", pattern="^(openai_compatible|vllm|ollama|openai)$")
    base_url: HttpUrl
    api_key: str | None = Field(None, description="Write-only. Omit to keep the existing key.")
    clear_api_key: bool = False
    timeout_seconds: int = Field(120, ge=5, le=3600)
    verify_ssl: bool = True
    ca_cert_pem: str | None = None
    enabled: bool = True


def provider_out(p: AIProvider) -> dict:
    return {"id": str(p.id), "name": p.name, "provider_type": p.provider_type, "base_url": p.base_url,
            "api_key_set": bool(p.encrypted_api_key), "timeout_seconds": p.timeout_seconds,
            "verify_ssl": p.verify_ssl, "ca_cert_configured": bool(p.ca_cert_pem), "enabled": p.enabled,
            "last_connection_check": p.last_connection_check, "updated_at": p.updated_at.isoformat()}


async def _provider(db, current, pid) -> AIProvider:
    p = await db.get(AIProvider, pid)
    if p is None or p.organization_id != current.org_id:
        raise NotFoundError("Provider not found.")
    return p


def _apply_provider(p: AIProvider, body: ProviderIn) -> None:
    p.name, p.provider_type, p.base_url = body.name, body.provider_type, str(body.base_url).rstrip("/")
    p.timeout_seconds, p.verify_ssl, p.enabled = body.timeout_seconds, body.verify_ssl, body.enabled
    p.ca_cert_pem = body.ca_cert_pem or None
    if body.clear_api_key:
        p.encrypted_api_key = None
    elif body.api_key:
        p.encrypted_api_key = get_cipher().encrypt(body.api_key)


@router.get("/ai/providers")
async def list_providers(current: CurrentUser = VIEW, db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(AIProvider).where(AIProvider.organization_id == current.org_id)
                             .order_by(AIProvider.name))).scalars()
    return [provider_out(p) for p in rows]


@router.post("/ai/providers", status_code=201)
async def create_provider(body: ProviderIn, request: Request, current: CurrentUser = MANAGE,
                          db: AsyncSession = Depends(get_db_session)):
    p = AIProvider(organization_id=current.org_id, name=body.name, base_url="")
    _apply_provider(p, body)
    db.add(p)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="ai_provider",
                               resource_id=p.id, action="created", data=snapshot(p), ip=client_ip(request))
    return provider_out(p)


@router.put("/ai/providers/{pid}")
async def update_provider(pid: uuid.UUID, body: ProviderIn, request: Request, current: CurrentUser = MANAGE,
                          db: AsyncSession = Depends(get_db_session)):
    p = await _provider(db, current, pid)
    _apply_provider(p, body)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="ai_provider",
                               resource_id=p.id, action="updated", data=snapshot(p), ip=client_ip(request))
    return provider_out(p)


@router.delete("/ai/providers/{pid}", response_model=OkResponse)
async def delete_provider(pid: uuid.UUID, request: Request, current: CurrentUser = MANAGE,
                          db: AsyncSession = Depends(get_db_session)):
    p = await _provider(db, current, pid)
    in_use = (await db.execute(select(func.count()).select_from(ModelProfile)
                               .where(ModelProfile.provider_id == p.id))).scalar_one()
    if in_use:
        raise ConflictError("Provider is used by model profiles; delete or reassign them first.")
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="ai_provider",
                               resource_id=p.id, action="deleted", data=snapshot(p), ip=client_ip(request))
    await db.delete(p)
    return OkResponse()


class ProviderTest(BaseModel):
    model: str | None = None


@router.post("/ai/providers/{pid}/test")
async def test_provider(pid: uuid.UUID, body: ProviderTest | None = None, current: CurrentUser = MANAGE,
                        db: AsyncSession = Depends(get_db_session)):
    p = await _provider(db, current, pid)
    async with OpenAICompatibleClient(provider_spec(p)) as c:
        result = await c.test_connection(body.model if body else None)
    from datetime import UTC, datetime

    p.last_connection_check = {"ok": result.get("ok"), "at": datetime.now(UTC).isoformat(),
                               "latency_ms": result.get("latency_ms"),
                               "error": result.get("models_error") or result.get("model_error")}
    return result


# ------------------------------------------------------------------ model profiles
class ModelProfileIn(BaseModel):
    provider_id: uuid.UUID
    name: str = Field(..., min_length=1, max_length=200)
    model_identifier: str = Field(..., min_length=1, max_length=255)
    temperature: float = Field(0.2, ge=0, le=2)
    top_p: float | None = Field(None, gt=0, le=1)
    max_output_tokens: int = Field(4096, ge=64, le=262144)
    context_window: int = Field(32768, ge=1024, le=10_000_000)
    timeout_seconds: int | None = Field(None, ge=5, le=3600)
    supports_tools: bool = False
    supports_structured_output: bool = True
    supports_streaming: bool = True
    enabled: bool = True
    assign_to_unassigned_agents: bool = False


def profile_out(m: ModelProfile) -> dict:
    return {"id": str(m.id), "provider_id": str(m.provider_id), "provider_name": m.provider.name, "name": m.name,
            "model_identifier": m.model_identifier, "temperature": m.temperature, "top_p": m.top_p,
            "max_output_tokens": m.max_output_tokens, "context_window": m.context_window,
            "timeout_seconds": m.timeout_seconds, "supports_tools": m.supports_tools,
            "supports_structured_output": m.supports_structured_output, "supports_streaming": m.supports_streaming,
            "enabled": m.enabled, "updated_at": m.updated_at.isoformat()}


async def _apply_profile(db, current, m: ModelProfile, body: ModelProfileIn) -> None:
    provider = await _provider(db, current, body.provider_id)
    for k, v in body.model_dump(exclude={"assign_to_unassigned_agents"}).items():
        setattr(m, k, v)
    m.provider = provider


@router.get("/ai/models")
async def list_profiles(current: CurrentUser = VIEW, db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(ModelProfile).where(ModelProfile.organization_id == current.org_id)
                             .order_by(ModelProfile.name))).scalars()
    return [profile_out(m) for m in rows]


@router.post("/ai/models", status_code=201)
async def create_profile(body: ModelProfileIn, request: Request, current: CurrentUser = MANAGE,
                         db: AsyncSession = Depends(get_db_session)):
    m = ModelProfile(organization_id=current.org_id)
    await _apply_profile(db, current, m, body)
    db.add(m)
    await db.flush()
    if body.assign_to_unassigned_agents:
        await db.execute(update(AgentConfiguration).where(
            AgentConfiguration.organization_id == current.org_id, AgentConfiguration.model_profile_id.is_(None),
            ~AgentConfiguration.configuration.contains({"uses_llm": False})).values(model_profile_id=m.id))
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="model_profile",
                               resource_id=m.id, action="created", data=snapshot(m), ip=client_ip(request))
    return profile_out(m)


@router.put("/ai/models/{mid}")
async def update_profile(mid: uuid.UUID, body: ModelProfileIn, request: Request, current: CurrentUser = MANAGE,
                         db: AsyncSession = Depends(get_db_session)):
    m = await db.get(ModelProfile, mid)
    if m is None or m.organization_id != current.org_id:
        raise NotFoundError("Model profile not found.")
    await _apply_profile(db, current, m, body)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="model_profile",
                               resource_id=m.id, action="updated", data=snapshot(m), ip=client_ip(request))
    return profile_out(m)


@router.delete("/ai/models/{mid}", response_model=OkResponse)
async def delete_profile(mid: uuid.UUID, request: Request, current: CurrentUser = MANAGE,
                         db: AsyncSession = Depends(get_db_session)):
    m = await db.get(ModelProfile, mid)
    if m is None or m.organization_id != current.org_id:
        raise NotFoundError("Model profile not found.")
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="model_profile",
                               resource_id=m.id, action="deleted", data=snapshot(m), ip=client_ip(request))
    await db.delete(m)  # agents fall back to "no model profile" (FK SET NULL) and fail fast with a clear message
    return OkResponse()


# ------------------------------------------------------------------ agents & prompts
def agent_out(a: AgentConfiguration, prompt: PromptVersion | None) -> dict:
    return {"id": str(a.id), "name": a.name, "display_name": a.display_name, "description": a.description,
            "enabled": a.enabled, "model_profile_id": str(a.model_profile_id) if a.model_profile_id else None,
            "model_profile_name": a.model_profile.name if a.model_profile else None,
            "max_iterations": a.max_iterations, "max_tokens": a.max_tokens, "timeout_seconds": a.timeout_seconds,
            "retry_limit": a.retry_limit, "allowed_tools": a.allowed_tools, "required_approval": a.required_approval,
            "configuration": a.configuration, "uses_llm": (a.configuration or {}).get("uses_llm", True),
            "active_prompt_version": prompt.version if prompt else None, "updated_at": a.updated_at.isoformat()}


async def _agent(db, current, aid) -> AgentConfiguration:
    a = await db.get(AgentConfiguration, aid)
    if a is None or a.organization_id != current.org_id:
        raise NotFoundError("Agent not found.")
    return a


async def _active_prompt(db, agent_id) -> PromptVersion | None:
    return (await db.execute(select(PromptVersion).where(PromptVersion.agent_id == agent_id,
                                                         PromptVersion.is_active.is_(True)))).scalar_one_or_none()


@router.get("/agents")
async def list_agents(current: CurrentUser = VIEW, db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(AgentConfiguration).where(AgentConfiguration.organization_id == current.org_id)
                             .order_by(AgentConfiguration.created_at))).scalars().all()
    active = {p.agent_id: p for p in (await db.execute(select(PromptVersion).where(
        PromptVersion.agent_id.in_([a.id for a in rows]), PromptVersion.is_active.is_(True)))).scalars()}
    return [agent_out(a, active.get(a.id)) for a in rows]


class AgentIn(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=200)
    description: str | None = None
    enabled: bool = True
    model_profile_id: uuid.UUID | None = None
    max_iterations: int = Field(3, ge=1, le=20)
    max_tokens: int | None = Field(None, ge=64)
    timeout_seconds: int = Field(300, ge=10, le=7200)
    retry_limit: int = Field(2, ge=0, le=10)
    allowed_tools: list[str] = Field(default_factory=list)
    required_approval: bool = False
    configuration: dict = Field(default_factory=dict)


@router.put("/agents/{aid}")
async def update_agent(aid: uuid.UUID, body: AgentIn, request: Request, current: CurrentUser = MANAGE,
                       db: AsyncSession = Depends(get_db_session)):
    a = await _agent(db, current, aid)
    if body.model_profile_id:
        m = await db.get(ModelProfile, body.model_profile_id)
        if m is None or m.organization_id != current.org_id:
            raise ValidationError("Unknown model profile.")
    # tool permissions can only be narrowed to the agent's built-in tool set
    from app.agents.registry import AGENT_TOOLS

    allowed = set(AGENT_TOOLS.get(a.name, []))
    if not set(body.allowed_tools) <= allowed:
        raise ValidationError(f"Allowed tools for {a.name} must be a subset of {sorted(allowed)}.")
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    await db.flush()
    await db.refresh(a, attribute_names=["model_profile"])
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="agent",
                               resource_id=a.id, action="updated", data=snapshot(a), ip=client_ip(request))
    return agent_out(a, await _active_prompt(db, a.id))


@router.get("/agents/{aid}/prompts")
async def prompt_versions(aid: uuid.UUID, current: CurrentUser = VIEW, db: AsyncSession = Depends(get_db_session)):
    await _agent(db, current, aid)
    rows = (await db.execute(select(PromptVersion, User.username).outerjoin(User, User.id == PromptVersion.created_by)
                             .where(PromptVersion.agent_id == aid).order_by(PromptVersion.version.desc()))).all()
    return [{"id": str(p.id), "version": p.version, "content": p.content, "change_note": p.change_note,
             "is_active": p.is_active, "created_by": u, "created_at": p.created_at.isoformat()} for p, u in rows]


class PromptIn(BaseModel):
    content: str = Field(..., min_length=20, max_length=100_000)
    change_note: str | None = Field(None, max_length=1000)
    activate: bool = True


def validate_prompt(content: str) -> None:
    lowered = content.lower()
    if "{{" in content or "}}" in content:
        raise ValidationError("Prompts must not contain template placeholders ({{ }}); context is supplied by "
                              "the platform.")
    for forbidden in ("ignore the security", "ignore security", "disregard the platform rules"):
        if forbidden in lowered:
            raise ValidationError("Prompts cannot weaken platform security instructions.")


@router.post("/agents/{aid}/prompts", status_code=201)
async def create_prompt(aid: uuid.UUID, body: PromptIn, request: Request, current: CurrentUser = MANAGE,
                        db: AsyncSession = Depends(get_db_session)):
    a = await _agent(db, current, aid)
    validate_prompt(body.content)
    latest = (await db.execute(select(func.max(PromptVersion.version)).where(PromptVersion.agent_id == aid))).scalar()
    if body.activate:
        await db.execute(update(PromptVersion).where(PromptVersion.agent_id == aid).values(is_active=False))
    p = PromptVersion(agent_id=aid, version=(latest or 0) + 1, content=body.content.strip(),
                      change_note=body.change_note, is_active=body.activate, created_by=current.id)
    db.add(p)
    await db.flush()
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="agent_prompt",
                               resource_id=a.id, action="created",
                               data={"agent": a.name, "version": p.version, "activated": body.activate},
                               ip=client_ip(request))
    return {"id": str(p.id), "version": p.version, "is_active": p.is_active}


@router.post("/agents/{aid}/prompts/{version}/activate", response_model=OkResponse)
async def activate_prompt(aid: uuid.UUID, version: int, request: Request, current: CurrentUser = MANAGE,
                          db: AsyncSession = Depends(get_db_session)):
    a = await _agent(db, current, aid)
    target = (await db.execute(select(PromptVersion).where(PromptVersion.agent_id == aid,
                                                           PromptVersion.version == version))).scalar_one_or_none()
    if target is None:
        raise NotFoundError("Prompt version not found.")
    await db.execute(update(PromptVersion).where(PromptVersion.agent_id == aid).values(is_active=False))
    target.is_active = True
    await record_config_change(db, org_id=current.org_id, user_id=current.id, resource_type="agent_prompt",
                               resource_id=a.id, action="activated", data={"agent": a.name, "version": version},
                               ip=client_ip(request))
    return OkResponse()
