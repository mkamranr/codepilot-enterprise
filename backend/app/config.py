"""Bootstrap/infrastructure settings.

Only infrastructure-level configuration and bootstrap secrets live here (spec §13.10, §28.5).
Everything operational (GitLab, AI providers, models, prompts, policies, execution profiles)
is stored in the database and managed from the Administration UI.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_name: str = "CodePilot Enterprise"
    # Public URL of the application (as seen by the browser), used for OAuth redirect URIs.
    app_url: str = "http://localhost"
    # Where the browser is sent after login. Defaults to app_url.
    frontend_url: str | None = None

    database_url: str = "postgresql+asyncpg://codepilot:codepilot@localhost:5432/codepilot"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"

    # Bootstrap secrets.
    encryption_key: str = Field(default="", description="Primary master key for secret encryption")
    encryption_keys_previous: str = Field(default="", description="Comma separated retired keys (rotation)")
    session_secret: str = ""

    session_cookie_name: str = "cp_session"
    csrf_cookie_name: str = "cp_csrf"
    session_ttl_hours: int = 12
    cookie_secure: bool = False

    default_timezone: str = "UTC"
    log_level: str = "INFO"
    log_json: bool = True

    max_concurrent_tasks: int = 5
    max_agent_iterations: int = 5

    repository_data_dir: Path = Path("/data/repositories")
    execution_data_dir: Path = Path("/data/execution")
    # Path inside the docker *host* namespace of execution_data_dir (needed for bind mounts
    # created by the sandbox worker through the Docker API). Defaults to execution_data_dir.
    execution_data_host_dir: str | None = None

    seed_file: Path = Path(__file__).parent / "seeds" / "defaults.yaml"

    # Optional bootstrap of the first GitLab instance (chicken-and-egg: an admin must be able to log in
    # before configuring GitLab in the UI). Ignored once an instance exists in the database.
    gitlab_bootstrap_name: str = "GitLab"
    gitlab_bootstrap_base_url: str = ""
    gitlab_bootstrap_client_id: str = ""
    gitlab_bootstrap_client_secret: str = ""
    gitlab_bootstrap_scopes: str = "api read_user"
    gitlab_bootstrap_verify_ssl: bool = True

    # Local administrator created at first start so GitLab can be configured from the UI. The password is only
    # used to create the account; later changes happen in the UI (or `python -m app.manage reset-admin-password`).
    admin_username: str = "admin"
    admin_password: str = ""

    # GitLab usernames that become Super Admin at first login. If empty, the first user becomes Super Admin.
    bootstrap_admin_usernames: str = ""

    # Default request limit per session (or client address) on every /api route; stricter limits apply to
    # sign-in, task creation, search and indexing. Use "0" to disable the default limit.
    rate_limit_default: str = "600/minute"
    # Bearer token required by /metrics when set (Prometheus scrape config: authorization.credentials).
    metrics_token: str = ""
    # How often the API process refreshes operational gauges (tasks, queues, agents, sandbox) from Postgres/Redis.
    metrics_refresh_seconds: int = 30

    celery_always_eager: bool = False
    sandbox_result_timeout_seconds: int = 3600
    # Dependency step of sandbox runs (Admin Settings -> Execution -> Package sources). The dependency network is an
    # internal Docker network whose only other member is the package proxy.
    sandbox_dependency_network: str = "codepilot-sandbox-deps"
    package_proxy_url: str = "http://package-proxy:3128"
    sandbox_dependency_cache_max_mb: int = 20480

    @model_validator(mode="after")
    def _production_requires_real_secrets(self) -> "Settings":
        if self.app_env != "production":
            return self
        problems = []
        if len(self.session_secret) < 32:
            problems.append("SESSION_SECRET must be at least 32 characters")
        if not self.encryption_key:
            problems.append("ENCRYPTION_KEY is required")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true (serve CodePilot over HTTPS)")
        if self.admin_password and len(self.admin_password) < 12:
            problems.append("ADMIN_PASSWORD must be at least 12 characters")
        if problems:
            raise ValueError("Refusing to start in production: " + "; ".join(problems))
        return self

    @property
    def psycopg_database_url(self) -> str:
        """URL in the libpq form expected by psycopg (LangGraph checkpointer)."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://").replace(
            "postgresql+psycopg://", "postgresql://"
        )

    @property
    def oauth_redirect_uri(self) -> str:
        return f"{self.app_url.rstrip('/')}/api/v1/auth/gitlab/callback"

    @property
    def post_login_url(self) -> str:
        return (self.frontend_url or self.app_url).rstrip("/")

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
