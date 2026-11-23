"""User-scoped GitLab access. Every call is made with the acting user's own OAuth token, so the platform
can never grant more GitLab access than the user already has (spec §14.3)."""

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import AuthorizationError, ConfigurationError, NotFoundError
from app.core.permissions import GITLAB_DEVELOPER, GITLAB_READ
from app.database.models import GitLabAccount, GitLabInstance, Project, ProjectAccess, User
from app.modules.approvals.policy_engine import PolicyService
from app.modules.gitlab.client import GitLabClient, access_level_of
from app.modules.gitlab.http import build_http_client
from app.modules.gitlab.token_provider import TokenProvider

ACCESS_TTL = timedelta(minutes=10)


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class GitLabService:
    def __init__(self, db: AsyncSession, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.db = db
        self.tokens = TokenProvider(session_factory)

    async def primary_instance(self, org_id: uuid.UUID, instance_id: uuid.UUID | None = None) -> GitLabInstance:
        q = select(GitLabInstance).where(GitLabInstance.organization_id == org_id, GitLabInstance.enabled.is_(True))
        if instance_id:
            q = q.where(GitLabInstance.id == instance_id)
        inst = (await self.db.execute(q.order_by(GitLabInstance.is_primary.desc()).limit(1))).scalar_one_or_none()
        if inst is None:
            raise ConfigurationError("GitLab integration is not configured or disabled.", code="gitlab_not_configured")
        return inst

    @asynccontextmanager
    async def client_for(self, user: User, instance: GitLabInstance, *, require_write: bool = False):
        token, scopes = await self.tokens.get_access_token(user.id, instance.id)
        if require_write and "api" not in scopes:
            raise AuthorizationError(
                "Your GitLab authorization does not include the 'api' scope required for write operations.",
                code="gitlab_scope_missing",
            )
        client = GitLabClient(build_http_client(instance), token)
        try:
            yield client
        finally:
            await client.aclose()

    async def account_for(self, user: User, instance: GitLabInstance) -> GitLabAccount | None:
        return (await self.db.execute(select(GitLabAccount).where(
            GitLabAccount.user_id == user.id, GitLabAccount.instance_id == instance.id))).scalar_one_or_none()

    # ------------------------------------------------------------------ project records
    async def upsert_project(self, instance: GitLabInstance, data: dict) -> Project:
        project = (await self.db.execute(select(Project).where(
            Project.instance_id == instance.id, Project.gitlab_project_id == int(data["id"])))).scalar_one_or_none()
        if project is None:
            project = Project(organization_id=instance.organization_id, instance_id=instance.id,
                              gitlab_project_id=int(data["id"]), name=data["name"],
                              path_with_namespace=data["path_with_namespace"])
            self.db.add(project)
        project.name = data["name"]
        project.path_with_namespace = data["path_with_namespace"]
        project.description = data.get("description")
        project.default_branch = data.get("default_branch")
        project.visibility = data.get("visibility")
        project.web_url = data.get("web_url")
        project.avatar_url = data.get("avatar_url")
        project.last_activity_at = _parse_dt(data.get("last_activity_at"))
        await self.db.flush()
        return project

    async def _cache_access(self, user: User, project: Project, level: int) -> None:
        row = (await self.db.execute(select(ProjectAccess).where(
            ProjectAccess.user_id == user.id, ProjectAccess.project_id == project.id))).scalar_one_or_none()
        now = datetime.now(UTC)
        if row is None:
            self.db.add(ProjectAccess(user_id=user.id, project_id=project.id, access_level=level, checked_at=now))
        else:
            row.access_level, row.checked_at = level, now
        await self.db.flush()

    async def _enforce_security_policy(self, user: User, data: dict) -> None:
        sec = await PolicyService(self.db).security(user.organization_id)
        if sec.allowed_project_ids and int(data["id"]) not in sec.allowed_project_ids:
            raise AuthorizationError("This project is not enabled for the platform by security policy.",
                                     code="project_not_allowed")
        if sec.allowed_group_paths:
            ns = (data.get("namespace") or {}).get("full_path") or data["path_with_namespace"].rsplit("/", 1)[0]
            if not any(ns == g or ns.startswith(g.rstrip("/") + "/") for g in sec.allowed_group_paths):
                raise AuthorizationError("This project's group is not enabled for the platform by security policy.",
                                         code="project_not_allowed")

    async def fetch_project(self, user: User, gitlab_project_id: int,
                            instance_id: uuid.UUID | None = None) -> tuple[Project, dict, int]:
        """Fetch live from GitLab as the user, upsert local record, refresh the access cache."""
        instance = await self.primary_instance(user.organization_id, instance_id)
        async with self.client_for(user, instance) as gl:
            data = await gl.get_project(gitlab_project_id)
        await self._enforce_security_policy(user, data)
        project = await self.upsert_project(instance, data)
        level = access_level_of(data)
        if level == 0 and data.get("visibility") in ("public", "internal"):
            level = GITLAB_READ  # can read, but is not a member
        await self._cache_access(user, project, level)
        return project, data, level

    async def ensure_access(self, user: User, project: Project, min_level: int = GITLAB_READ, *,
                            force_refresh: bool = False) -> int:
        """Verify (cached for ACCESS_TTL) that the user has at least ``min_level`` on the project in GitLab."""
        if project.organization_id != user.organization_id:
            raise NotFoundError("Project not found.")
        row = (await self.db.execute(select(ProjectAccess).where(
            ProjectAccess.user_id == user.id, ProjectAccess.project_id == project.id))).scalar_one_or_none()
        fresh = row is not None and datetime.now(UTC) - row.checked_at < ACCESS_TTL
        # write-level checks are always re-validated against GitLab
        if row is not None and fresh and not force_refresh and min_level < GITLAB_DEVELOPER:
            level = row.access_level
        else:
            _, _, level = await self.fetch_project(user, project.gitlab_project_id, project.instance_id)
        if level < min_level:
            raise AuthorizationError(
                "Your GitLab role on this project does not allow this operation.",
                code="gitlab_access_insufficient",
                details={"required_access_level": min_level, "access_level": level},
            )
        return level
