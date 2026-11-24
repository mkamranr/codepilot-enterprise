"""Idempotent bootstrap: organization, roles, default policies, agents + prompts, execution profiles,
and (optionally) the first GitLab instance from bootstrap environment variables."""

import logging
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.encryption import get_cipher
from app.core.permissions import DEFAULT_ROLES
from app.database.models import (
    AgentConfiguration,
    ExecutionProfile,
    GitLabInstance,
    Organization,
    Policy,
    PromptVersion,
    Role,
    SystemSettings,
)
from app.modules.approvals.policy_engine import SecurityPolicy, WorkflowPolicy

log = logging.getLogger(__name__)
AGENTS_DIR = Path(__file__).resolve().parents[2] / "agents"


def default_prompt(agent_name: str) -> str | None:
    path = AGENTS_DIR / agent_name / "prompts" / "default.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else None


async def ensure_bootstrap(db: AsyncSession) -> Organization:
    settings = get_settings()
    seed = yaml.safe_load(settings.seed_file.read_text(encoding="utf-8")) or {}

    org = (await db.execute(select(Organization).where(Organization.slug == "default"))).scalar_one_or_none()
    if org is None:
        general = seed.get("general_settings", {})
        org = Organization(name=general.get("organization_name", "Default Organization"), slug="default")
        db.add(org)
        await db.flush()
        db.add(SystemSettings(organization_id=org.id, settings=general))
        log.info("Created default organization")

    existing_roles = {r.name for r in (await db.execute(select(Role).where(Role.organization_id == org.id))).scalars()}
    for name, spec in DEFAULT_ROLES.items():
        if name not in existing_roles:
            db.add(Role(organization_id=org.id, name=name, display_name=spec["display_name"],
                        permissions=spec["permissions"], is_system=True))

    await db.flush()
    if settings.admin_password:
        from app.modules.authentication.local_accounts import ensure_local_admin

        await ensure_local_admin(db, org.id, settings.admin_username, settings.admin_password)

    for kind, model in (("workflow", WorkflowPolicy), ("security", SecurityPolicy)):
        exists = (await db.execute(select(Policy.id).where(
            Policy.organization_id == org.id, Policy.kind == kind, Policy.project_id.is_(None)))).first()
        if not exists:
            db.add(Policy(organization_id=org.id, kind=kind, project_id=None,
                          settings=model().model_dump(mode="json")))

    agents = {a.name: a for a in (await db.execute(
        select(AgentConfiguration).where(AgentConfiguration.organization_id == org.id))).scalars()}
    for spec in seed.get("agents", []):
        if spec["name"] in agents:
            continue
        agent = AgentConfiguration(
            organization_id=org.id,
            name=spec["name"],
            display_name=spec["display_name"],
            description=spec.get("description"),
            max_iterations=spec.get("max_iterations", 3),
            timeout_seconds=spec.get("timeout_seconds", 300),
            retry_limit=spec.get("retry_limit", 2),
            allowed_tools=spec.get("allowed_tools", []),
            configuration=spec.get("configuration", {}),
        )
        db.add(agent)
        await db.flush()
        prompt = default_prompt(spec["name"])
        if prompt:
            db.add(PromptVersion(agent_id=agent.id, version=1, content=prompt, is_active=True,
                                 change_note="Default prompt"))

    profiles = {p.name for p in (await db.execute(
        select(ExecutionProfile).where(ExecutionProfile.organization_id == org.id))).scalars()}
    for spec in seed.get("execution_profiles", []):
        if spec["name"] not in profiles:
            db.add(ExecutionProfile(organization_id=org.id, **spec))

    has_instance = (await db.execute(select(GitLabInstance.id).where(
        GitLabInstance.organization_id == org.id))).first()
    if not has_instance and settings.gitlab_bootstrap_base_url:
        base = settings.gitlab_bootstrap_base_url.rstrip("/")
        db.add(GitLabInstance(
            organization_id=org.id,
            name=settings.gitlab_bootstrap_name,
            base_url=base,
            api_url=f"{base}/api/v4",
            oauth_client_id=settings.gitlab_bootstrap_client_id or None,
            encrypted_client_secret=get_cipher().encrypt(settings.gitlab_bootstrap_client_secret),
            oauth_scopes=settings.gitlab_bootstrap_scopes.split(),
            ssl_verify=settings.gitlab_bootstrap_verify_ssl,
            is_primary=True,
            enabled=True,
        ))
        log.info("Bootstrapped GitLab instance from environment", extra={"base_url": base})
    await db.flush()
    return org
