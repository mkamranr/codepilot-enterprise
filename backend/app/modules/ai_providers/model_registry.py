"""Resolves an agent's runtime configuration from the database on *every* invocation.

This is what makes AI behaviour configuration-driven: changing the vLLM endpoint, a model profile, a
prompt version or agent limits in Administration takes effect on the next agent step of any running
task — no rebuild, no restart.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import get_cipher
from app.core.exceptions import ConfigurationError
from app.database.models import AgentConfiguration, AIProvider, ModelProfile, PromptVersion
from app.modules.ai_providers.openai_compatible import ModelParams, OpenAICompatibleClient, ProviderSpec


@dataclass
class AgentRuntime:
    agent_id: uuid.UUID
    agent_name: str
    display_name: str
    system_prompt: str
    prompt_version: int
    model_profile_id: uuid.UUID
    model_profile_name: str
    params: ModelParams
    provider: ProviderSpec
    provider_name: str
    context_window: int
    max_iterations: int
    retry_limit: int
    timeout_seconds: int
    allowed_tools: list[str]
    settings: dict


def provider_spec(p: AIProvider) -> ProviderSpec:
    return ProviderSpec(key=str(p.id), base_url=p.base_url, api_key=get_cipher().decrypt(p.encrypted_api_key),
                        timeout_seconds=p.timeout_seconds, verify_ssl=p.verify_ssl, ca_cert_pem=p.ca_cert_pem)


class AgentRuntimeResolver:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def resolve(self, org_id: uuid.UUID, agent_name: str) -> AgentRuntime:
        agent = (await self.db.execute(select(AgentConfiguration).where(
            AgentConfiguration.organization_id == org_id, AgentConfiguration.name == agent_name))).scalar_one_or_none()
        if agent is None:
            raise ConfigurationError(f"Agent '{agent_name}' is not configured.", code="agent_not_configured")
        if not agent.enabled:
            raise ConfigurationError(f"Agent '{agent.display_name}' is disabled by an administrator.",
                                     code="agent_disabled")
        if agent.model_profile_id is None:
            raise ConfigurationError(
                f"Agent '{agent.display_name}' has no model profile. Assign one under "
                "Administration > Agent Configuration.", code="agent_model_missing")
        profile = await self.db.get(ModelProfile, agent.model_profile_id)
        if profile is None or not profile.enabled:
            raise ConfigurationError(f"Model profile for agent '{agent.display_name}' is disabled.",
                                     code="model_profile_disabled")
        provider = await self.db.get(AIProvider, profile.provider_id)
        if provider is None or not provider.enabled:
            raise ConfigurationError(f"AI provider for model profile '{profile.name}' is disabled.",
                                     code="ai_provider_disabled")
        prompt = (await self.db.execute(select(PromptVersion).where(
            PromptVersion.agent_id == agent.id, PromptVersion.is_active.is_(True)))).scalar_one_or_none()
        if prompt is None:
            raise ConfigurationError(f"Agent '{agent.display_name}' has no active prompt.", code="agent_prompt_missing")
        max_tokens = min(profile.max_output_tokens, agent.max_tokens) if agent.max_tokens else profile.max_output_tokens
        return AgentRuntime(
            agent_id=agent.id, agent_name=agent.name, display_name=agent.display_name,
            system_prompt=prompt.content, prompt_version=prompt.version,
            model_profile_id=profile.id, model_profile_name=profile.name,
            params=ModelParams(model=profile.model_identifier, temperature=profile.temperature, top_p=profile.top_p,
                               max_output_tokens=max_tokens,
                               supports_structured_output=profile.supports_structured_output,
                               timeout_seconds=profile.timeout_seconds or agent.timeout_seconds),
            provider=provider_spec(provider), provider_name=provider.name, context_window=profile.context_window,
            max_iterations=agent.max_iterations, retry_limit=agent.retry_limit, timeout_seconds=agent.timeout_seconds,
            allowed_tools=list(agent.allowed_tools or []), settings=dict(agent.configuration or {}),
        )


def client_for(runtime: AgentRuntime) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(runtime.provider)
