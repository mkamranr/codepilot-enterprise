"""GitLab instances, per-user accounts (OAuth tokens), cached projects and user project preferences."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, Timestamps, UUIDPk


class GitLabInstance(UUIDPk, Timestamps, Base):
    __tablename__ = "gitlab_instances"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(Text)
    api_url: Mapped[str] = mapped_column(Text)
    oauth_client_id: Mapped[str | None] = mapped_column(Text)
    encrypted_client_secret: Mapped[str | None] = mapped_column(Text)
    oauth_scopes: Mapped[list[str]] = mapped_column(JSONB, default=lambda: ["api", "read_user"])
    redirect_uri: Mapped[str | None] = mapped_column(Text)
    ssl_verify: Mapped[bool] = mapped_column(Boolean, default=True)
    ca_cert_pem: Mapped[str | None] = mapped_column(Text)
    proxy_url: Mapped[str | None] = mapped_column(Text)
    api_timeout_seconds: Mapped[int] = mapped_column(Integer, default=30)
    connect_timeout_seconds: Mapped[int] = mapped_column(Integer, default=10)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    # Optional service-integration token (spec 5.1). NEVER used for user-initiated operations.
    encrypted_service_token: Mapped[str | None] = mapped_column(Text)
    last_connection_check: Mapped[dict | None] = mapped_column(JSONB)


class GitLabAccount(UUIDPk, Base):
    __tablename__ = "gitlab_accounts"
    __table_args__ = (UniqueConstraint("instance_id", "gitlab_user_id"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    instance_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("gitlab_instances.id", ondelete="CASCADE"))
    gitlab_user_id: Mapped[int] = mapped_column(BigInteger)
    gitlab_username: Mapped[str] = mapped_column(String(255))
    access_token_encrypted: Mapped[str | None] = mapped_column(Text)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Project(UUIDPk, Timestamps, Base):
    """Local record of a GitLab project the platform has interacted with (not an access grant)."""

    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("instance_id", "gitlab_project_id"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    instance_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("gitlab_instances.id", ondelete="CASCADE"))
    gitlab_project_id: Mapped[int] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(255))
    path_with_namespace: Mapped[str] = mapped_column(String(1024))
    description: Mapped[str | None] = mapped_column(Text)
    default_branch: Mapped[str | None] = mapped_column(String(255))
    visibility: Mapped[str | None] = mapped_column(String(50))
    web_url: Mapped[str | None] = mapped_column(Text)
    avatar_url: Mapped[str | None] = mapped_column(Text)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectAccess(UUIDPk, Base):
    """Short-lived cache of a user's GitLab access level for a project (re-validated after TTL)."""

    __tablename__ = "project_access"
    __table_args__ = (UniqueConstraint("user_id", "project_id"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    access_level: Mapped[int] = mapped_column(Integer)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserProjectPreference(UUIDPk, Base):
    __tablename__ = "user_project_preferences"
    __table_args__ = (UniqueConstraint("user_id", "project_id"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    last_visited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RepositoryIndex(UUIDPk, Timestamps, Base):
    __tablename__ = "repository_indexes"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    branch: Mapped[str] = mapped_column(String(255))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default="pending")
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    symbol_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # One row per index run (history). status: pending|running|completed|up_to_date|failed
    mode: Mapped[str] = mapped_column(String(20), default="incremental")  # incremental|full
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual|auto
    triggered_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    previous_commit_sha: Mapped[str | None] = mapped_column(String(64))
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    embedding_model: Mapped[str | None] = mapped_column(String(255))
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
