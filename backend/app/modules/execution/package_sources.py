"""Package sources for the sandbox dependency step (Admin Settings → Configuration → Execution).

Stored in ``system_settings.settings["package_sources"]``. Disabled by default: without it, sandboxes never reach
any network (no runtime internet dependency unless explicitly configured). When enabled, dependency commands of an
execution profile run behind the package proxy, which only lets through connections to ``allowed_hosts`` plus the
hosts of the configured mirrors. For air-gapped networks, point the mirrors at an internal Nexus/Artifactory and
remove the public registries from the allow-list.
"""

import re
import uuid
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import SystemSettings

PUBLIC_REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "repo.maven.apache.org",
                     "repo1.maven.org", "api.nuget.org", "globalcdn.nuget.org"]
HOST_RE = re.compile(r"^(\*\.)?[a-zA-Z0-9]([a-zA-Z0-9.\-]{0,251}[a-zA-Z0-9])?(:\d{1,5})?$")


class PackageSources(BaseModel):
    enabled: bool = False
    allowed_hosts: list[str] = Field(default_factory=lambda: list(PUBLIC_REGISTRIES), max_length=200)
    pip_index_url: str | None = Field(None, max_length=500)
    npm_registry: str | None = Field(None, max_length=500)
    maven_mirror_url: str | None = Field(None, max_length=500)
    nuget_source_url: str | None = Field(None, max_length=500)
    ca_certificate: str | None = Field(None, max_length=50_000)
    cache_enabled: bool = True

    @field_validator("allowed_hosts")
    @classmethod
    def _hosts(cls, v: list[str]) -> list[str]:
        out = []
        for h in (x.strip().lower() for x in v):
            if not h:
                continue
            if not HOST_RE.match(h):
                raise ValueError(f"Not a host name (optionally *.domain or host:port): {h!r}")
            out.append(h)
        return list(dict.fromkeys(out))

    @field_validator("pip_index_url", "npm_registry", "maven_mirror_url", "nuget_source_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        v = (v or "").strip() or None
        if v:
            parts = urlsplit(v)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError(f"Must be an http(s) URL: {v!r}")
            if parts.username or parts.password:
                raise ValueError("Do not put credentials in mirror URLs; use a mirror that allows anonymous reads.")
        return v

    @field_validator("ca_certificate")
    @classmethod
    def _pem(cls, v: str | None) -> str | None:
        v = (v or "").strip() or None
        if v and "-----BEGIN CERTIFICATE-----" not in v:
            raise ValueError("The CA certificate must be PEM encoded.")
        return v

    def effective_hosts(self) -> list[str]:
        """Allow-list plus the host (and non-default port) of every configured mirror."""
        hosts = list(self.allowed_hosts)
        for url in (self.pip_index_url, self.npm_registry, self.maven_mirror_url, self.nuget_source_url):
            if url:
                parts = urlsplit(url)
                hosts.append(f"{parts.hostname}:{parts.port}" if parts.port else (parts.hostname or ""))
        return list(dict.fromkeys(h for h in hosts if h))


async def get_package_sources(db: AsyncSession, org_id: uuid.UUID) -> PackageSources:
    row = (await db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
           ).scalar_one_or_none()
    return PackageSources.model_validate(((row.settings or {}) if row else {}).get("package_sources") or {})


async def save_package_sources(db: AsyncSession, org_id: uuid.UUID, value: PackageSources) -> None:
    row = (await db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
           ).scalar_one_or_none()
    if row is None:
        row = SystemSettings(organization_id=org_id, settings={})
        db.add(row)
    row.settings = {**(row.settings or {}), "package_sources": value.model_dump(mode="json")}
    await db.flush()
