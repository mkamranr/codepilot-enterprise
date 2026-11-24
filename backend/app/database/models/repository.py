"""Persistent repository index (spec §9): files, symbols, chunks (full-text searchable) and dependencies.

One logical index per (project, branch). Rows always reflect the commit of the last completed index run;
vectors for chunks live in Qdrant under the chunk id (``RepositoryChunk.id``).
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Computed, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPk


class RepositoryFile(UUIDPk, Base):
    __tablename__ = "repository_files"
    __table_args__ = (UniqueConstraint("project_id", "branch", "path"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    branch: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(50))
    role: Mapped[str] = mapped_column(String(30), default="source")  # source|test|api|model|config|docs|build
    size: Mapped[int] = mapped_column(Integer, default=0)
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64))
    imports: Mapped[list[str]] = mapped_column(JSONB, default=list)
    facts: Mapped[dict] = mapped_column(JSONB, default=dict)  # e.g. API endpoints, model names
    indexed_commit: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RepositorySymbol(UUIDPk, Base):
    __tablename__ = "repository_symbols"
    __table_args__ = (Index("ix_repository_symbols_lookup", "project_id", "branch", "name"),)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repository_files.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    branch: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(30))
    parent: Mapped[str | None] = mapped_column(String(500))
    line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)


class RepositoryChunk(UUIDPk, Base):
    __tablename__ = "repository_chunks"
    __table_args__ = (
        Index("ix_repository_chunks_scope", "project_id", "branch"),
        Index("ix_repository_chunks_tsv", "search_vector", postgresql_using="gin"),
    )
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repository_files.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    branch: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(50))
    chunk_index: Mapped[int] = mapped_column(Integer)
    chunk_type: Mapped[str] = mapped_column(String(30))  # function|class|method|module|section
    symbol_name: Mapped[str | None] = mapped_column(String(500))
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    # Identifiers split into words (snake_case / camelCase) so "validate token" finds validateToken.
    search_text: Mapped[str] = mapped_column(Text)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', search_text)", persisted=True))
    content_hash: Mapped[str] = mapped_column(String(64))
    embedded: Mapped[bool] = mapped_column(Boolean, default=False)


class RepositoryDependency(UUIDPk, Base):
    __tablename__ = "repository_dependencies"
    __table_args__ = (Index("ix_repository_dependencies_scope", "project_id", "branch"),)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repository_files.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    branch: Mapped[str] = mapped_column(String(255))
    source_path: Mapped[str] = mapped_column(Text)
    target_path: Mapped[str | None] = mapped_column(Text)  # set when the import resolves to a repository file
    module: Mapped[str] = mapped_column(Text)
    external: Mapped[bool] = mapped_column(Boolean, default=False)
