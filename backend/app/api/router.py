from fastapi import APIRouter

from app.api.v1 import agents, approvals, auth, gitlab, overview, repository, tasks
from app.api.v1.admin import ai as admin_ai
from app.api.v1.admin import platform as admin_platform

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(gitlab.router)
api_router.include_router(tasks.router)
api_router.include_router(approvals.router)
api_router.include_router(overview.router)
api_router.include_router(agents.router)
api_router.include_router(repository.router)
api_router.include_router(admin_ai.router)
api_router.include_router(admin_platform.router)
