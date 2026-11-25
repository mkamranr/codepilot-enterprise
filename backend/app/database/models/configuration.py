"""Administrator-managed configuration: AI providers, models, agents, prompts, execution, policies."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, Timestamps, UUIDPk, utcnow


class AIProvider(UUIDPk, Timestamps, Base):
    __tablename__ = "ai_providers"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    provider_type: Mapped[str] = mapped_column(String(50), default="openai_compatible")
    base_url: Mapped[str] = mapped_column(Text)
    encrypted_api_key: Mapped[str | None] = mapped_column(Text)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    verify_ssl: Mapped[bool] = mapped_column(Boolean, default=True)
    ca_cert_pem: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_connection_check: Mapped[dict | None] = mapped_column(JSONB)


class ModelProfile(UUIDPk, Timestamps, Base):
    __tablename__ = "model_profiles"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_providers.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(200))
    model_identifier: Mapped[str] = mapped_column(String(255))
    temperature: Mapped[float] = mapped_column(Float, default=0.2)
    top_p: Mapped[float | None] = mapped_column(Float)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=4096)
    context_window: Mapped[int] = mapped_column(Integer, default=32768)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    supports_tools: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_structured_output: Mapped[bool] = mapped_column(Boolean, default=True)
    supports_streaming: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    provider: Mapped[AIProvider] = relationship(lazy="joined")


class AgentConfiguration(UUIDPk, Timestamps, Base):
    __tablename__ = "agent_configurations"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    display_name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    model_profile_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_profiles.id", ondelete="SET NULL"))
    max_iterations: Mapped[int] = mapped_column(Integer, default=3)
    max_tokens: Mapped[int | None] = mapped_column(Integer)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=300)
    retry_limit: Mapped[int] = mapped_column(Integer, default=2)
    allowed_tools: Mapped[list[str]] = mapped_column(JSONB, default=list)
    required_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    configuration: Mapped[dict] = mapped_column(JSONB, default=dict)

    model_profile: Mapped[ModelProfile | None] = relationship(lazy="joined")


class PromptVersion(UUIDPk, Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version"),)
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_configurations.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    change_note: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExecutionProfile(UUIDPk, Timestamps, Base):
    __tablename__ = "execution_profiles"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(50))
    image: Mapped[str] = mapped_column(String(500))
    cpu_limit: Mapped[float] = mapped_column(Float, default=2.0)
    memory_limit_mb: Mapped[int] = mapped_column(Integer, default=2048)
    pids_limit: Mapped[int] = mapped_column(Integer, default=512)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=900)
    network_policy: Mapped[str] = mapped_column(String(30), default="none")  # none | bridge
    allowed_commands: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Ordered default validation commands: [{"kind": "test", "command": "pytest -q"}]
    default_commands: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    detect_files: Mapped[list[str]] = mapped_column(JSONB, default=list)
    environment: Mapped[dict] = mapped_column(JSONB, default=dict)
    package_install_policy: Mapped[str] = mapped_column(String(30), default="deny")
    # Dependency step (needs Package sources enabled): [{"command": "npm ci --ignore-scripts",
    # "when_exists": ["package-lock.json"], "unless_exists": ["node_modules"]}]
    dependency_commands: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    dependency_paths: Mapped[list[str]] = mapped_column(JSONB, default=list)  # cached, e.g. ["node_modules"]
    dependency_key_files: Mapped[list[str]] = mapped_column(JSONB, default=list)  # cache key, e.g. ["package*.json"]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Policy(UUIDPk, Base):
    """Workflow / security policy documents. scope=global (project_id NULL) or scope=project."""

    __tablename__ = "policies"
    __table_args__ = (UniqueConstraint("organization_id", "kind", "project_id"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # workflow | security
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SystemSettings(UUIDPk, Base):
    __tablename__ = "system_settings"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), unique=True
    )
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ConfigVersion(UUIDPk, Base):
    """Immutable history of configuration changes (secrets masked)."""

    __tablename__ = "config_versions"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    resource_type: Mapped[str] = mapped_column(String(100))
    resource_id: Mapped[uuid.UUID | None] = mapped_column()
    action: Mapped[str] = mapped_column(String(30))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
