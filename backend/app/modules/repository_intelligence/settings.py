"""Repository indexing configuration (Admin Settings → Configuration → Repository Indexing).

Stored in ``system_settings.settings["indexing"]`` and resolved on every index run / search, so changes apply
without a restart. Semantic search is enabled by assigning an embedding model profile; without one the index
still provides keyword, exact, symbol, file and dependency lookup.
"""

import uuid
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AIProvider, ModelProfile, SystemSettings
from app.modules.ai_providers.model_registry import provider_spec
from app.modules.ai_providers.openai_compatible import ProviderSpec


class IndexingSettings(BaseModel):
    enabled: bool = True
    embedding_model_profile_id: uuid.UUID | None = None
    embedding_batch_size: int = Field(32, ge=1, le=512)
    chunk_max_lines: int = Field(120, ge=20, le=1000)
    chunk_overlap_lines: int = Field(10, ge=0, le=200)
    max_files: int = Field(20_000, ge=100, le=200_000)
    exclude_patterns: list[str] = Field(default_factory=list, max_length=500)
    auto_refresh_minutes: int = Field(0, ge=0, le=10_080, description="0 = off")


async def get_indexing_settings(db: AsyncSession, org_id: uuid.UUID) -> IndexingSettings:
    row = (await db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
           ).scalar_one_or_none()
    return IndexingSettings.model_validate(((row.settings or {}) if row else {}).get("indexing") or {})


async def save_indexing_settings(db: AsyncSession, org_id: uuid.UUID, value: IndexingSettings) -> None:
    row = (await db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
           ).scalar_one_or_none()
    if row is None:
        row = SystemSettings(organization_id=org_id, settings={})
        db.add(row)
    row.settings = {**(row.settings or {}), "indexing": value.model_dump(mode="json")}
    await db.flush()


@dataclass
class EmbeddingRuntime:
    provider: ProviderSpec
    model: str
    profile_name: str

    @property
    def label(self) -> str:
        return f"{self.profile_name} ({self.model})"


async def resolve_embedding(db: AsyncSession, settings: IndexingSettings) -> tuple[EmbeddingRuntime | None, str | None]:
    """(runtime, reason-when-unavailable)."""
    if settings.embedding_model_profile_id is None:
        return None, "No embedding model is assigned (Admin Settings → Configuration → Repository Indexing)."
    profile = await db.get(ModelProfile, settings.embedding_model_profile_id)
    if profile is None or not profile.enabled:
        return None, "The embedding model profile is missing or disabled."
    provider = await db.get(AIProvider, profile.provider_id)
    if provider is None or not provider.enabled:
        return None, "The AI provider of the embedding model is disabled."
    return EmbeddingRuntime(provider_spec(provider), profile.model_identifier, profile.name), None
