"""Workflow-side interface to sandbox execution. The workflow worker only *submits* requests; the dedicated
sandbox worker (queue ``sandbox``) executes them in isolated containers."""

import asyncio
from typing import Protocol

from app.config import get_settings
from app.core.exceptions import ExecutionError
from app.modules.execution.schemas import SandboxRequest, SandboxResult


class SandboxRunner(Protocol):
    async def run(self, request: SandboxRequest) -> SandboxResult: ...


class CelerySandboxRunner:
    async def run(self, request: SandboxRequest) -> SandboxResult:
        from app.workers.celery_app import celery_app

        async_result = celery_app.send_task("sandbox.run", args=[request.model_dump(mode="json")], queue="sandbox")
        timeout = get_settings().sandbox_result_timeout_seconds
        try:
            payload = await asyncio.to_thread(async_result.get, timeout=timeout, disable_sync_subtasks=False,
                                              propagate=True)
        except Exception as exc:
            raise ExecutionError(f"Sandbox execution failed: {type(exc).__name__}", retryable=True) from exc
        return SandboxResult.model_validate(payload)
