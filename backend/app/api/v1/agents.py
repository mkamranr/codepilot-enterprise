"""Agent roster with live status and performance, computed from agent executions the user may see."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import P
from app.database.session import get_db_session
from app.dependencies import CurrentUser, require_permission
from app.modules.engineering_tasks.insights import agent_detail, agents_overview

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("")
async def list_agents(days: int = Query(30, ge=1, le=365),
                      current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                      db: AsyncSession = Depends(get_db_session)):
    return await agents_overview(db, current, days)


@router.get("/{name}")
async def get_agent(name: str, days: int = Query(30, ge=1, le=365),
                    current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                    db: AsyncSession = Depends(get_db_session)):
    agent = await agent_detail(db, current, name, days)
    if agent is None:
        raise NotFoundError("Agent not found.", code="agent_not_found")
    return agent
