from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.execution.sandbox_manager import SandboxRunner


@dataclass
class WorkflowDeps:
    """Non-serializable collaborators of workflow nodes (injected, never checkpointed)."""

    session_factory: async_sessionmaker[AsyncSession]
    sandbox: SandboxRunner
    psycopg_url: str
