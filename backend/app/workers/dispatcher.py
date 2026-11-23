"""How the API hands work to background workers. The API never runs workflows itself."""

from typing import Any, Protocol


class WorkflowDispatcher(Protocol):
    def start(self, task_id: str) -> None: ...

    def resume(self, task_id: str, resume: dict[str, Any] | None) -> None: ...


class CeleryDispatcher:
    def start(self, task_id: str) -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("workflows.run", args=[task_id, None], queue="workflows")

    def resume(self, task_id: str, resume: dict[str, Any] | None) -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("workflows.run", args=[task_id, resume], queue="workflows")


class RecordingDispatcher:
    """Used by API tests: records dispatch requests without running anything."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    def start(self, task_id: str) -> None:
        self.calls.append(("start", task_id, None))

    def resume(self, task_id: str, resume: dict[str, Any] | None) -> None:
        self.calls.append(("resume", task_id, resume))
