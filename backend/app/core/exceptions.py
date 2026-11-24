"""Application exception hierarchy (spec §19)."""

from datetime import UTC, datetime
from typing import Any


class ApplicationError(Exception):
    code: str = "application_error"
    status_code: int = 500
    message: str = "An unexpected error occurred."
    retryable: bool = False

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        task_id: str | None = None,
        retryable: bool | None = None,
        status_code: int | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.details = details or {}
        self.task_id = task_id
        if retryable is not None:
            self.retryable = retryable
        if status_code is not None:
            self.status_code = status_code
        self.timestamp = datetime.now(UTC)
        super().__init__(self.message)

    def to_dict(self, include_details: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "timestamp": self.timestamp.isoformat(),
        }
        if self.task_id:
            data["task_id"] = self.task_id
        if include_details and self.details:
            data["details"] = self.details
        return data


class AuthenticationError(ApplicationError):
    code = "authentication_error"
    status_code = 401
    message = "Authentication required."


class AuthorizationError(ApplicationError):
    code = "authorization_error"
    status_code = 403
    message = "You do not have permission to perform this action."


class NotFoundError(ApplicationError):
    code = "not_found"
    status_code = 404
    message = "Resource not found."


class ValidationError(ApplicationError):
    code = "validation_error"
    status_code = 422
    message = "Invalid request."


class ConflictError(ApplicationError):
    code = "conflict"
    status_code = 409
    message = "The resource is in a conflicting state."


class GitLabIntegrationError(ApplicationError):
    code = "gitlab_error"
    status_code = 502
    message = "GitLab request failed."


class LLMProviderError(ApplicationError):
    code = "llm_provider_error"
    status_code = 502
    message = "The AI provider request failed."


class RepositoryError(ApplicationError):
    code = "repository_error"
    status_code = 500
    message = "Repository operation failed."


class ExecutionError(ApplicationError):
    code = "execution_error"
    status_code = 500
    message = "Sandbox execution failed."


class WorkflowError(ApplicationError):
    code = "workflow_error"
    status_code = 409
    message = "Workflow error."


class ApprovalError(ApplicationError):
    code = "approval_error"
    status_code = 409
    message = "Approval cannot be processed."


class ConfigurationError(ApplicationError):
    code = "configuration_error"
    status_code = 422
    message = "Configuration is missing or invalid."


class RateLimitedError(ApplicationError):
    code = "rate_limited"
    status_code = 429
    message = "Too many requests. Please slow down."
    retryable = True
