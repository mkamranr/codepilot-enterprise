from fastapi import APIRouter

from app.api.v1 import agents, approvals, auth, gitlab, overview, repository, tasks
from app.api.v1.admin import access as admin_access
from app.api.v1.admin import ai as admin_ai
from app.api.v1.admin import platform as admin_platform
from app.config import get_settings
from app.core.rate_limit import rate_limit

_default = get_settings().rate_limit_default
api_router = APIRouter(dependencies=[rate_limit(_default, "api")] if _default not in ("", "0") else [])
api_router.include_router(auth.router)
api_router.include_router(gitlab.router)
api_router.include_router(tasks.router)
api_router.include_router(approvals.router)
api_router.include_router(overview.router)
api_router.include_router(agents.router)
api_router.include_router(repository.router)
api_router.include_router(admin_ai.router)
api_router.include_router(admin_platform.router)
api_router.include_router(admin_access.router)
