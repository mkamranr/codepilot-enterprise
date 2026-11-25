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


class DependencySpec(BaseModel):
    """Dependency step of a sandbox run (commands with ``kind == "dependencies"``).

    The commands run first, in a container whose only network is the dependency network (reachable: the package
    proxy, which allows only ``allowed_hosts``). The installed ``paths`` are cached per ``cache_scope`` (project)
    and key files, then the remaining commands run with no network at all.
    """

    paths: list[str] = Field(default_factory=list)
    key_files: list[str] = Field(default_factory=list)
    cache_scope: str
    cache_enabled: bool = True
    allowed_hosts: list[str] = Field(default_factory=list)
    pip_index_url: str | None = None
    npm_registry: str | None = None
    maven_mirror_url: str | None = None
    nuget_source_url: str | None = None
    ca_certificate: str | None = None


class SandboxCommand(BaseModel):
    kind: str = "test"  # test | lint | build | dependencies
    command: str
    argv: list[str]


class SandboxRequest(BaseModel):
    task_id: str
    run_id: str
    workspace: str  # path of the task workspace, relative to REPOSITORY_DATA_DIR
    profile: SandboxProfile
    commands: list[SandboxCommand]
    dependencies: DependencySpec | None = None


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
