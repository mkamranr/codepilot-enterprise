from pydantic import BaseModel, Field


class SandboxProfile(BaseModel):
    name: str
    image: str
    cpu_limit: float
    memory_limit_mb: int
    pids_limit: int
    timeout_seconds: int
    network_policy: str = "none"
    environment: dict[str, str] = Field(default_factory=dict)


class SandboxCommand(BaseModel):
    kind: str = "test"
    command: str
    argv: list[str]


class SandboxRequest(BaseModel):
    task_id: str
    run_id: str
    workspace: str  # path of the task workspace, relative to REPOSITORY_DATA_DIR
    profile: SandboxProfile
    commands: list[SandboxCommand]


class TestCase(BaseModel):
    __test__ = False
    name: str
    classname: str | None = None
    status: str  # passed | failed | error | skipped
    duration_ms: int = 0
    message: str | None = None
    details: str | None = None


class CommandResult(BaseModel):
    command: str
    kind: str
    status: str  # passed | failed | error | timeout
    exit_code: int | None
    duration_ms: int
    output: str
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    cases: list[TestCase] = Field(default_factory=list)


class SandboxResult(BaseModel):
    run_id: str
    results: list[CommandResult]
    error: str | None = None
