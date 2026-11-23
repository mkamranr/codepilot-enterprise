"""Sandbox worker (queue ``sandbox``): the only component with Docker API access (through
docker-socket-proxy). Runs repository commands in hardened, network-isolated, disposable containers."""

from app.core.logging import configure_logging
from app.modules.execution.schemas import SandboxRequest
from app.workers.celery_app import celery_app

configure_logging()


@celery_app.task(name="sandbox.run", acks_late=False)  # never auto-redeliver: commands may have side effects
def run_sandbox(request: dict) -> dict:
    from app.modules.execution.docker_executor import DockerSandboxExecutor

    result = DockerSandboxExecutor().execute(SandboxRequest.model_validate(request))
    return result.model_dump(mode="json")
