# ProjectSpecification.md
# Autonomous Software Engineering Agent
## Product Requirements, System Architecture & Implementation Specification

**Product Category:** Enterprise AI Software Engineering Platform  
**Working Product Name:** CodePilot Enterprise  
**Document Version:** 1.0  
**Status:** Initial Product Specification  
**Architecture:** Modular Monolith with Asynchronous Agent Execution  
**Deployment:** Docker / Docker Compose  
**Backend:** Python / FastAPI  
**Frontend:** React / TypeScript  
**Database:** PostgreSQL  
**AI Orchestration:** LangGraph  
**LLM Integration:** OpenAI-compatible API / vLLM  
**Source Control:** GitLab  
**Primary Integration:** GitLab OAuth / API

---

# 1. Product Overview

## 1.1 Vision

Build an enterprise-grade Autonomous Software Engineering Agent that integrates directly with GitLab and assists development teams throughout the software development lifecycle.

The platform should understand software repositories, investigate issues, analyze source code, propose implementation plans, modify code, execute tests, review changes, and create GitLab Merge Requests.

It should behave like an autonomous software engineering team consisting of specialized AI agents.

Unlike conventional AI coding assistants that primarily generate code from prompts, this product will operate against actual GitLab projects, branches, commits, issues, and merge requests.

The platform should provide a controlled environment where AI agents can perform engineering tasks with configurable autonomy and human approval.

## 1.2 Core Objectives

1. Provide seamless GitLab authentication and integration.
2. Allow users to access authorized GitLab projects.
3. Analyze complete repositories and understand their architecture.
4. Investigate GitLab issues and identify root causes.
5. Generate structured implementation plans.
6. Modify source code using specialized AI agents.
7. Execute unit tests, integration tests, and static analysis.
8. Review generated changes before submission.
9. Automatically create GitLab Merge Requests.
10. Provide traceability for every AI-generated modification.
11. Allow administrators to configure LLMs, GitLab, execution environments, security policies, and system behavior.
12. Support self-hosted LLMs and isolated enterprise environments.

## 1.3 Product Positioning

The product is an AI-powered software engineering automation platform.

It is not intended to be:

- A generic AI chat application.
- A simple GitLab issue summarizer.
- A code completion plugin.
- A basic code-generation interface.
- A wrapper around an LLM API.

It should function as a controlled autonomous engineering environment.

## 1.4 Primary Users

### Software Developer
- Connect GitLab account.
- Browse accessible projects.
- Select issues.
- Request AI analysis.
- Review implementation plans.
- Monitor coding tasks.
- Review generated changes.
- Approve or reject Merge Requests.

### Technical Lead
- Review architecture recommendations.
- Review AI-generated implementations.
- Monitor engineering task quality.
- Approve sensitive modifications.
- Track agent execution history.

### Administrator
- Configure GitLab connectivity.
- Configure authentication.
- Configure LLM providers and models.
- Configure agent behavior.
- Configure execution environments.
- Configure security and approval policies.
- Manage users and access permissions.
- Monitor system health.

### Platform Operator
- Monitor background workers.
- Inspect failed executions.
- Monitor resource utilization.
- Review execution logs.
- Manage operational settings.

---

# 2. Functional Scope

The application will be developed around the following modules.

| Module | Responsibility |
|---|---|
| Authentication | GitLab OAuth login and application sessions |
| GitLab Integration | Projects, repositories, issues, branches, commits and MRs |
| Repository Intelligence | Repository indexing and architectural understanding |
| Task Management | Engineering tasks and execution lifecycle |
| AI Orchestrator | LangGraph-based agent coordination |
| Planning Agent | Technical investigation and implementation planning |
| Architecture Agent | Repository architecture and design analysis |
| Coding Agent | Source code modifications |
| Testing Agent | Test generation and execution |
| Review Agent | Code quality and security review |
| GitLab Agent | Branch creation, commits and Merge Requests |
| Execution Engine | Isolated code execution |
| Knowledge Management | Repository context and semantic retrieval |
| Configuration Management | Centralized administrator settings |
| Audit & Observability | Execution history, logs and metrics |
| Notifications | Task updates and approval notifications |

---

# 3. Technology Stack

The implementation should use mature, maintainable technologies.

## 3.1 Backend

| Component | Technology |
|---|---|
| Programming Language | Python 3.12+ |
| API Framework | FastAPI |
| API Validation | Pydantic v2 |
| ORM | SQLAlchemy 2 |
| Database Migrations | Alembic |
| Database | PostgreSQL 16+ |
| Authentication | OAuth 2.0 / OpenID Connect where supported |
| Background Jobs | Celery |
| Task Broker | Redis |
| Agent Orchestration | LangGraph |
| GitLab Integration | python-gitlab / GitLab REST API |
| Git Operations | GitPython / Git CLI |
| Repository Parsing | Tree-sitter |
| Semantic Search | Qdrant |
| LLM Client | OpenAI-compatible client |
| Logging | Structured JSON logging |
| API Documentation | OpenAPI / Swagger |

## 3.2 Frontend

| Component | Technology |
|---|---|
| Framework | React |
| Language | TypeScript |
| Build Tool | Vite |
| UI Components | shadcn/ui with Radix primitives |
| Styling | Tailwind CSS |
| Server State | TanStack Query |
| Client State | Zustand |
| Routing | React Router |
| Forms | React Hook Form |
| Validation | Zod |
| Tables | TanStack Table |
| Code Editor | Monaco Editor |
| Graph Visualization | React Flow |
| Charts | Recharts |
| Icons | Lucide |

The frontend should use reusable components and a consistent design system.

## 3.3 Infrastructure

| Component | Technology |
|---|---|
| Containers | Docker |
| Orchestration | Docker Compose |
| Reverse Proxy | Nginx |
| Application Server | Uvicorn |
| Persistent Storage | Docker Volumes |
| Monitoring | Prometheus |
| Dashboards | Grafana |
| Health Checks | FastAPI Health Endpoints |

## 3.4 AI Infrastructure

The application must not be coupled to a particular model provider.

Supported providers:

- Self-hosted vLLM.
- OpenAI-compatible API endpoints.
- Ollama-compatible endpoints where applicable.
- OpenAI API (optional).
- Other configurable OpenAI-compatible inference servers.

Model configuration must support:

- Base URL.
- API key.
- Model identifier.
- Temperature.
- Maximum output tokens.
- Request timeout.
- Context window.
- Streaming support.
- Tool-calling support.
- Provider type.
- Enabled/disabled status.

The system must be able to use different models for different agent responsibilities.

Example:

| Agent | Model Profile |
|---|---|
| Repository Analyzer | Medium reasoning model |
| Architecture Agent | Large reasoning model |
| Coding Agent | Code-specialized model |
| Testing Agent | Code-specialized model |
| Review Agent | Independent reasoning model |
| Summarization Agent | Small, fast model |

Model profiles must be administrator-configurable.

---

# 4. High-Level Architecture

## 4.1 Architectural Approach

Use a modular monolith for the initial implementation.

The application should have clearly separated backend modules, services, repositories, agent definitions, and execution workers.

Do not start with microservices. Internal module boundaries should allow future extraction into independent services.

The architecture should separate:

1. User-facing API.
2. GitLab integration.
3. AI orchestration.
4. Repository intelligence.
5. Code execution.
6. Background task processing.
7. Persistent application data.
8. System configuration.

## 4.2 Architecture Diagram

```mermaid
flowchart TB
    U[Developer / Administrator]
    UI[React Enterprise Web UI]
    N[Nginx Reverse Proxy]
    API[FastAPI Backend]

    AUTH[Authentication Module]
    GL[GitLab Integration]
    TASK[Task Management]
    REPO[Repository Intelligence]
    CFG[Configuration Management]
    AUDIT[Audit and Monitoring]

    ORCH[LangGraph Orchestrator]

    PLAN[Planning Agent]
    ARCH[Architecture Agent]
    CODE[Coding Agent]
    TEST[Testing Agent]
    REVIEW[Review Agent]
    MR[GitLab MR Agent]

    WORKER[Background Workers]
    EXEC[Isolated Execution Engine]

    DB[(PostgreSQL)]
    REDIS[(Redis)]
    QDRANT[(Qdrant)]
    GITLAB[GitLab Server]
    LLM[vLLM / OpenAI-Compatible LLM]

    U --> UI
    UI --> N
    N --> API

    API --> AUTH
    API --> GL
    API --> TASK
    API --> REPO
    API --> CFG
    API --> AUDIT

    TASK --> ORCH

    ORCH --> PLAN
    PLAN --> ARCH
    ARCH --> CODE
    CODE --> TEST
    TEST --> REVIEW
    REVIEW --> MR

    PLAN --> LLM
    ARCH --> LLM
    CODE --> LLM
    TEST --> LLM
    REVIEW --> LLM

    ORCH --> WORKER
    WORKER --> EXEC
    WORKER --> REDIS

    GL <--> GITLAB
    EXEC --> GITLAB

    API --> DB
    TASK --> DB
    REPO --> QDRANT
    AUTH --> DB
    CFG --> DB
    AUDIT --> DB
```

## 4.3 Core Design Principles

- Backend modules must not directly access another module's internal database implementation.
- Use service interfaces for cross-module communication.
- All long-running engineering tasks must execute asynchronously.
- Every task must have a persistent execution state.
- Agent execution must be resumable where possible.
- Human approval must be supported as a first-class workflow state.
- All GitLab operations must be auditable.
- All generated code must be associated with a GitLab project, branch and task.
- LLM provider configuration must be independent of agent implementation.
- Repository execution must be isolated from the application backend.
- Never execute repository code directly inside the FastAPI container.

---

# 5. GitLab Integration

GitLab integration is a central component of the product.

The system must support both GitLab.com and self-managed GitLab installations.

## 5.1 GitLab Authentication

Users must be able to log in using their GitLab accounts.

Implement OAuth 2.0 Authorization Code flow.

For supported GitLab deployments, configure the application as an OAuth application within GitLab.

### Authentication Workflow

```mermaid
sequenceDiagram
    actor User
    participant UI
    participant API
    participant GitLab
    participant DB

    User->>UI: Click Login with GitLab
    UI->>API: Request OAuth authorization URL
    API-->>UI: GitLab authorization URL
    UI->>GitLab: Redirect to authorization page
    User->>GitLab: Authenticate and authorize
    GitLab->>UI: Redirect with authorization code
    UI->>API: Submit callback code
    API->>GitLab: Exchange code for access token
    GitLab-->>API: Access token and user profile
    API->>DB: Create or update user
    API->>DB: Create application session
    API-->>UI: Set secure session cookie
    UI-->>User: Open application dashboard
```

### OAuth Requirements

- GitLab OAuth application configuration.
- Configurable GitLab instance URL.
- Configurable client ID.
- Configurable client secret.
- Configurable callback URL.
- Configurable scopes.
- OAuth state validation.
- PKCE where supported.
- Secure token handling.
- Refresh token support where available.
- Token expiration handling.
- Logout and session revocation.
- GitLab account identity synchronization.

Use the minimum GitLab scopes required for the selected functionality.

Suggested scopes, subject to the deployed GitLab version:

- `read_user`
- `read_api`
- `api` only where required for write operations.

Do not request unrestricted permissions by default if a narrower permission set is sufficient.

### Important Authentication Rule

GitLab credentials must never be collected through an application-created username/password form.

Users authenticate directly with GitLab.

The application receives authorization through OAuth.

For deployments where administrators do not want OAuth, support administrator-configured alternative authentication through GitLab-issued access tokens for service integrations, but do not confuse this with user login.

## 5.2 GitLab Instance Configuration

The administrator must configure:

- GitLab instance name.
- GitLab base URL.
- GitLab API URL.
- OAuth client ID.
- OAuth client secret.
- Redirect URI.
- OAuth scopes.
- Connection timeout.
- API timeout.
- SSL verification.
- Custom CA certificate.
- Proxy settings where required.
- Enable/disable integration.

The configuration must support internal GitLab instances with private certificates.

## 5.3 GitLab Project Discovery

After login, users should see all GitLab projects accessible to their account, subject to GitLab permissions.

Project listing must support:

- Project name.
- Namespace.
- Description.
- Visibility.
- Default branch.
- Last activity.
- Repository URL.
- Project avatar.
- User access level.
- Search and filtering.

Users must be able to:

- Search projects.
- Select favorite projects.
- Pin frequently used projects.
- View recently accessed projects.
- Open project details.

Do not assume all GitLab projects are accessible to all users.

Every operation must respect the user's GitLab authorization.

## 5.4 Repository Access

The platform must support:

- Repository cloning.
- Branch listing.
- Commit listing.
- Commit metadata.
- File browsing.
- File content retrieval.
- Repository tree traversal.
- Branch creation.
- Commit creation.
- Merge Request creation.
- Merge Request updates.
- Merge Request comments.
- Issue retrieval.

Use authenticated Git operations without exposing credentials in command-line logs.

## 5.5 GitLab Issues

Users should be able to select an issue as the starting point for an engineering task.

Display:

- Issue title.
- Description.
- Issue number.
- Labels.
- Assignee.
- Author.
- Milestone.
- State.
- Creation date.
- Updated date.
- Comments.
- Related issues.
- Related Merge Requests.

Allow users to start an AI engineering task directly from an issue.

The AI system should retrieve the issue description and relevant comments as initial task context.

## 5.6 GitLab Branch Strategy

Never allow an agent to modify the default branch directly.

Every engineering task must use an isolated working branch.

Branch naming convention:

```text
ai-agent/<issue-number>-<short-description>
```

Example:

```text
ai-agent/142-fix-user-authentication
```

Branch names must be configurable.

The application must support:

- Existing branch selection.
- New branch creation.
- Base branch selection.
- Branch conflict detection.
- Branch existence validation.
- Repository synchronization before modification.

## 5.7 Merge Request Creation

The GitLab Agent should create a Merge Request only after successful completion of the configured workflow gates.

MR content should include:

- Task summary.
- Original issue reference.
- Problem analysis.
- Implementation details.
- Files modified.
- Tests executed.
- Test results.
- Security review results.
- AI-generated change disclosure.
- Known limitations.

The MR must include a configurable label, for example:

```text
ai-generated
```

The user must be able to open the MR directly from the application.

The application must not automatically merge MRs unless an administrator explicitly enables a restricted policy and the workflow satisfies its approval requirements.

---

# 6. Autonomous Engineering Workflow

## 6.1 Workflow Overview

The main functionality revolves around an engineering task.

An engineering task may originate from:

- GitLab issue.
- User-defined engineering request.
- Bug report.
- Feature request.
- Refactoring request.
- Technical debt request.

The task follows a structured workflow.

```mermaid
flowchart TD
    A[Create Engineering Task]
    B[Select GitLab Project]
    C[Select Issue or Enter Requirement]
    D[Retrieve Repository Context]
    E[Architecture Analysis]
    F[Implementation Planning]
    G{Plan Approval Required?}
    H[Human Approval]
    I[Create Working Branch]
    J[Code Implementation]
    K[Execute Tests]
    L{Tests Passed?}
    M[Analyze and Fix Failures]
    N[Independent Code Review]
    O{Review Passed?}
    P[Human Review]
    Q[Create GitLab Merge Request]
    R[Task Completed]

    A --> B --> C --> D --> E --> F --> G
    G -->|Yes| H --> I
    G -->|No| I
    I --> J --> K --> L
    L -->|No| M --> J
    L -->|Yes| N --> O
    O -->|No| J
    O -->|Yes| P --> Q --> R
```

All workflow transitions must be persistent and validated.

## 6.2 Task Lifecycle

Use the following statuses:

| Status | Description |
|---|---|
| Draft | Task created but not submitted |
| Queued | Waiting for execution |
| Initializing | Preparing repository and execution environment |
| Analyzing | Investigating repository and issue |
| Planning | Preparing implementation plan |
| Awaiting Approval | Waiting for user approval |
| Coding | Source code modification |
| Testing | Running automated tests |
| Reviewing | Reviewing generated changes |
| Fixing | Correcting detected issues |
| Awaiting MR Approval | Waiting for permission to create MR |
| Creating MR | Publishing changes to GitLab |
| Completed | Successfully completed |
| Failed | Execution failed |
| Cancelled | User cancelled the task |

Each status transition must have a timestamp and associated audit event.

## 6.3 Task Creation Screen

Users should be able to create an engineering task through a dedicated workflow.

Required fields:

- GitLab instance.
- Project.
- Task type.
- Source issue (optional).
- Base branch.
- Task description.
- Expected outcome.
- Additional instructions.
- Execution mode.

Task types:

- Bug Fix.
- Feature Implementation.
- Refactoring.
- Performance Optimization.
- Security Improvement.
- Test Generation.
- Documentation.
- Custom Engineering Task.

Execution modes:

**Assisted Mode**

The agent analyzes and proposes changes, but requires user approval at defined stages.

**Supervised Autonomous Mode**

The agent executes the complete workflow automatically but pauses at configured approval checkpoints.

**Autonomous Mode**

The agent executes permitted operations without routine approvals. Mandatory security restrictions and protected branch policies still apply.

The administrator determines which modes are available to each user or project.

---

# 7. Multi-Agent Architecture

Use LangGraph for workflow orchestration.

Each agent should have a clear responsibility, structured input/output schemas and limited tool permissions.

Do not create one enormous agent prompt responsible for the complete workflow.

## 7.1 Agent Responsibilities

### Agent 1: Repository Analyzer

Purpose: Understand the repository before engineering work begins.

Responsibilities:

- Analyze repository structure.
- Identify programming languages.
- Identify frameworks.
- Identify package managers.
- Identify application entry points.
- Detect architectural patterns.
- Identify API endpoints.
- Identify database layers.
- Identify testing frameworks.
- Identify dependency relationships.
- Identify configuration files.
- Build repository summaries.

Output:

```json
{
  "project_type": "FastAPI Application",
  "languages": ["Python", "JavaScript"],
  "frameworks": ["FastAPI", "React"],
  "architecture": "Modular Monolith",
  "entry_points": [],
  "modules": [],
  "dependencies": [],
  "test_frameworks": [],
  "repository_summary": ""
}
```

### Agent 2: Issue Investigation Agent

Purpose: Understand the engineering problem.

Responsibilities:

- Read GitLab issue.
- Analyze issue comments.
- Extract expected behavior.
- Identify reproduction steps.
- Identify affected components.
- Identify possible root causes.
- Determine missing information.
- Identify related code.

Output:

- Problem statement.
- Expected behavior.
- Actual behavior.
- Root cause hypotheses.
- Affected modules.
- Evidence.
- Investigation confidence.
- Missing information.

The agent must distinguish verified facts from assumptions.

### Agent 3: Architecture Agent

Purpose: Determine the appropriate implementation approach.

Responsibilities:

- Evaluate existing architecture.
- Identify impacted modules.
- Review dependencies.
- Identify architectural risks.
- Propose implementation approach.
- Identify database changes.
- Identify API changes.
- Identify backward compatibility concerns.
- Recommend design patterns where appropriate.

Output must include:

- Architecture assessment.
- Proposed solution.
- Files likely to change.
- New files required.
- Database migration requirements.
- API contract changes.
- Security implications.
- Performance implications.

### Agent 4: Planning Agent

Purpose: Convert engineering requirements into executable implementation steps.

Example output:

```json
{
  "summary": "Fix token expiration handling",
  "steps": [
    {
      "step": 1,
      "description": "Inspect authentication middleware",
      "files": ["app/auth/middleware.py"],
      "expected_result": "Understand existing expiration behavior"
    },
    {
      "step": 2,
      "description": "Implement token expiration validation",
      "files": ["app/auth/middleware.py"],
      "expected_result": "Expired tokens are rejected"
    },
    {
      "step": 3,
      "description": "Add regression tests",
      "files": ["tests/test_auth.py"],
      "expected_result": "Expiration scenarios are covered"
    }
  ],
  "risks": [],
  "acceptance_criteria": []
}
```

The plan must be visible and editable before execution when approval is required.

### Agent 5: Coding Agent

Purpose: Implement the approved engineering plan.

Responsibilities:

- Read relevant source files.
- Understand coding conventions.
- Modify existing code.
- Create new files.
- Update dependencies when necessary.
- Generate database migrations.
- Add tests.
- Preserve existing behavior.
- Follow repository conventions.
- Explain each modification.

The Coding Agent must work within a controlled repository workspace.

It must not have unrestricted access to the application host.

All modifications must be recorded as file changes.

### Agent 6: Testing Agent

Purpose: Validate implementation.

Responsibilities:

- Identify available tests.
- Run relevant unit tests.
- Run integration tests.
- Run linting.
- Run formatting checks.
- Run type checking.
- Identify test failures.
- Analyze stack traces.
- Recommend corrections.
- Verify regression tests.

Test execution should use repository-defined commands where possible.

Support configurable command templates.

Examples:

```bash
pytest
npm test
npm run lint
dotnet test
```

The platform must not assume that every repository uses Python or JavaScript.

### Agent 7: Code Review Agent

Purpose: Independently review generated modifications.

Responsibilities:

- Review Git diff.
- Detect logical errors.
- Identify security vulnerabilities.
- Detect performance issues.
- Detect poor error handling.
- Detect missing validation.
- Detect duplicated code.
- Detect potential regressions.
- Check test coverage.
- Check architectural consistency.

Each finding should contain:

- Severity.
- Category.
- File.
- Line number.
- Description.
- Evidence.
- Recommended correction.

Severity levels:

- Critical.
- High.
- Medium.
- Low.
- Informational.

The reviewer must distinguish confirmed issues from potential concerns.

### Agent 8: GitLab Integration Agent

Purpose: Perform GitLab operations.

Responsibilities:

- Create branches.
- Commit changes.
- Push branches.
- Create Merge Requests.
- Add labels.
- Add descriptions.
- Add issue references.
- Post comments.
- Retrieve MR status.

This agent should use dedicated GitLab service methods rather than unrestricted shell commands.

### Agent 9: Workflow Supervisor

Purpose: Coordinate the workflow.

Responsibilities:

- Maintain workflow state.
- Validate agent outputs.
- Determine next agent.
- Handle failures.
- Enforce retry limits.
- Enforce approval checkpoints.
- Track execution budgets.
- Prevent infinite loops.
- Cancel execution when requested.

The supervisor must use deterministic workflow transitions wherever possible.

---

# 8. LangGraph Workflow Design

## 8.1 Shared Workflow State

Use a typed state object.

```python
class EngineeringTaskState(TypedDict):
    task_id: str
    user_id: str
    project_id: str

    gitlab_project_id: int
    issue_id: int | None

    repository_path: str
    base_branch: str
    working_branch: str

    task_description: str
    task_type: str

    repository_context: dict
    issue_analysis: dict
    architecture_analysis: dict
    implementation_plan: dict

    plan_approved: bool

    changed_files: list
    code_changes: dict

    test_results: dict
    review_results: dict

    execution_attempts: int
    workflow_status: str

    approval_required: bool
    pending_approval: str | None

    merge_request: dict | None
    errors: list
```

All state fields must be serializable.

Do not store raw model clients, open file handles or other non-serializable objects in workflow state.

## 8.2 Workflow Persistence

Use LangGraph checkpointing with a PostgreSQL-backed checkpointer.

Every task must have a unique thread identifier.

Example:

```text
thread_id = engineering-task-<task_id>
```

This enables:

- Workflow resumption.
- Human-in-the-loop approvals.
- Recovery after worker restarts.
- Execution history.
- Inspection of previous agent outputs.

Sensitive tokens must never be stored in workflow state.

## 8.3 Human-in-the-Loop

Implement interrupt/resume functionality.

Approval checkpoints:

1. Implementation plan approval.
2. Permission to modify repository.
3. Permission to execute potentially sensitive commands.
4. Approval of high-risk changes.
5. Merge Request creation approval.

Approval policies should be configurable globally and per project.

## 8.4 Retry and Recovery

Configuration:

- Maximum agent retries.
- Maximum coding iterations.
- Maximum testing iterations.
- Maximum workflow duration.
- Maximum token budget.
- Maximum execution cost where applicable.

When retries are exhausted:

- Mark the task as failed or awaiting intervention.
- Preserve execution context.
- Record the error.
- Provide a recovery option.

The system must never silently discard failed task state.

---

# 9. Repository Intelligence

Repository understanding is essential for reliable code modifications.

## 9.1 Repository Indexing

When a project is selected for the first time, offer repository indexing.

Indexing should be incremental.

Supported information:

- Directory structure.
- Source code files.
- Programming languages.
- Classes and functions.
- Imports.
- Dependency relationships.
- API definitions.
- Database models.
- Configuration files.
- Test files.
- Documentation.

Use Tree-sitter for syntax-aware parsing.

Do not treat the entire repository as a single text document.

## 9.2 File Exclusions

Respect:

- `.gitignore`.
- `.dockerignore`.
- Configured exclusion patterns.
- Binary file exclusions.
- Generated build directories.
- Dependency directories.
- Configured sensitive-file exclusions.

Default exclusions:

```text
.git/
node_modules/
venv/
.venv/
__pycache__/
dist/
build/
coverage/
vendor/
bin/
obj/
*.lock
*.min.js
*.map
```

Lock files may still be retrieved when explicitly required for dependency analysis.

Never index secrets, private keys, credential files or environment files by default.

## 9.3 Semantic Indexing

Use Qdrant for semantic retrieval.

Each indexed chunk must contain metadata:

```json
{
  "project_id": "uuid",
  "repository_id": "gitlab-project-id",
  "branch": "main",
  "file_path": "app/auth/service.py",
  "language": "python",
  "symbol_name": "validate_token",
  "chunk_type": "function",
  "commit_sha": "abc123",
  "content_hash": "sha256",
  "visibility": "project"
}
```

Repository retrieval must support:

- Semantic search.
- Exact keyword search.
- Symbol lookup.
- File lookup.
- Dependency lookup.
- Branch-aware context.

Implement hybrid retrieval using keyword and vector search.

The final retrieved context must always be checked against the actual repository version before modification.

## 9.4 Context Management

Implement a repository context builder that selects relevant files based on:

- Issue description.
- Architecture analysis.
- Symbol dependencies.
- Existing tests.
- Related implementation.
- Recent commits.

Do not send entire repositories to the LLM.

Use a context budget based on model capabilities.

---

# 10. Code Execution Engine

This is one of the most security-sensitive modules.

AI-generated code must execute in isolated environments.

## 10.1 Execution Architecture

Use separate Docker containers for repository execution.

The FastAPI backend and orchestration workers must not execute arbitrary repository code directly.

Execution architecture:

```text
FastAPI
   |
   v
Task Queue
   |
   v
Execution Worker
   |
   v
Sandbox Manager
   |
   v
Isolated Docker Container
   |
   +-- Repository Workspace
   +-- Test Execution
   +-- Linting
   +-- Build Validation
   +-- Test Results
```

## 10.2 Security Requirements

Every execution environment must have:

- Non-root user.
- CPU limits.
- Memory limits.
- Execution timeout.
- Process limits.
- Restricted filesystem access.
- Read-only base filesystem where possible.
- Controlled writable workspace.
- No Docker socket access.
- No host filesystem access.
- Network disabled by default.
- Explicitly approved network access where required.

Never mount the Docker socket into an untrusted execution container.

Prefer a dedicated sandbox worker or isolated execution service.

Do not assume that a Docker container alone provides a sufficient security boundary for hostile code. High-risk environments should use additional isolation such as dedicated VMs or microVMs.

## 10.3 Execution Profiles

Administrators should configure execution profiles.

Examples:

| Profile | Runtime | Use |
|---|---|---|
| Python | Python image | Python projects |
| Node.js | Node image | React / Node projects |
| .NET | .NET SDK image | .NET projects |
| Java | JDK image | Java projects |
| Custom | Custom image | Enterprise projects |

Each profile should support:

- Container image.
- CPU allocation.
- Memory allocation.
- Timeout.
- Environment variables.
- Network policy.
- Allowed commands.
- Package installation policy.
- Workspace configuration.

For air-gapped deployments, all images must be locally available.

The application must not automatically download execution images from the internet.

---

# 11. User Interface and Product Design

## 11.1 Design Philosophy

The interface must look like a professional enterprise software product.

Avoid the typical AI-generated application appearance.

Do not use:

- Default dark-only interfaces.
- Excessive gradients.
- Glowing purple and blue effects.
- Oversized hero sections.
- Excessive rounded cards.
- Decorative animated backgrounds.
- Unnecessary AI-themed illustrations.
- Generic chatbot layouts as the main interface.

The primary experience should be a clean engineering workspace.

### Visual Direction

Use a light-first enterprise design inspired by mature developer platforms.

Reference design characteristics:

- GitLab.
- Linear.
- GitHub.
- JetBrains IDE interfaces.
- Enterprise observability platforms.

These are design references, not assets to copy.

### Color Palette

| Element | Color |
|---|---|
| Main Background | #F7F8FA |
| Sidebar | #FFFFFF |
| Primary Surface | #FFFFFF |
| Primary Text | #202938 |
| Secondary Text | #667085 |
| Border | #E5E7EB |
| Primary Action | #2563EB |
| Success | #15803D |
| Warning | #D97706 |
| Danger | #DC2626 |
| Information | #0F766E |

Use a restrained color system.

Dark mode can be provided as an optional user preference, but light mode must be the default.

## 11.2 Application Layout

Desktop layout:

```text
+---------------------------------------------------------------+
| Logo    Search                     Notifications  User Profile|
+------------+--------------------------------------------------+
|            |                                                  |
| Sidebar    | Main Content                                     |
|            |                                                  |
| Overview   |                                                  |
| Projects   |                                                  |
| Tasks      |                                                  |
| Activity   |                                                  |
| Approvals  |                                                  |
| Analytics  |                                                  |
|            |                                                  |
|            |                                                  |
|            |                                                  |
|-----------------------------                                  |
| Settings   |                                                  |
+------------+--------------------------------------------------+
```

Sidebar should be collapsible.

Use a fixed navigation structure with appropriate active-state indicators.

## 11.3 Main Navigation

### Workspace

- Overview.
- Projects.
- Engineering Tasks.
- Activity.
- Approvals.
- Analytics.

### Administration

Visible only to authorized administrators:

- User Management.
- GitLab Configuration.
- AI Model Configuration.
- Agent Configuration.
- Execution Environments.
- Security Policies.
- Notifications.
- System Settings.

### User Menu

- My Profile.
- Preferences.
- Connected GitLab Account.
- Theme.
- Logout.

---

# 12. UI Screen Specifications

## 12.1 Login Page

A clean enterprise login page.

Layout:

Left side:
- Product logo.
- Product name.
- Short product description.
- Minimal illustration or subtle technical graphic.

Right side:
- Sign in with GitLab button.
- GitLab instance information.
- Authentication error messages.
- Terms and privacy links.

The GitLab login button should be the primary authentication method.

For installations with multiple GitLab instances, users may select an administrator-approved instance before authentication.

Do not expose client secrets or sensitive configuration in the browser.

## 12.2 Dashboard

The dashboard should provide an overview of engineering activities.

Top section:

- Welcome message.
- Create Engineering Task button.
- GitLab connection status.
- Active project count.

Summary metrics:

| Metric | Description |
|---|---|
| Total Tasks | Engineering tasks created |
| Active Tasks | Currently executing |
| Completed | Successfully completed |
| Awaiting Approval | Tasks requiring intervention |
| Merge Requests | AI-generated MRs |
| Success Rate | Completed tasks / eligible completed tasks |

Main sections:

**Recent Engineering Tasks**

A table containing:

- Task.
- Project.
- Type.
- Status.
- Created by.
- Last updated.
- Actions.

**Active Agent Executions**

Display active workflows with progress and current agent.

**Pending Approvals**

Display tasks requiring user attention.

**Recent Activity**

Display recent engineering operations.

**Project Activity**

Show project-level task distribution.

Use real metrics derived from application data.

Do not hardcode dashboard numbers.

## 12.3 Projects Page

Display GitLab projects in a professional table or grid.

Default table columns:

- Project.
- Namespace.
- Default Branch.
- Last Activity.
- Visibility.
- Access Level.
- Last Indexed.
- Actions.

Features:

- Search.
- Filter.
- Sort.
- Pagination.
- Favorite.
- Open Project.

Clicking a project opens its project workspace.

## 12.4 Project Workspace

Project workspace tabs:

1. Overview.
2. Repository.
3. Issues.
4. Branches.
5. Engineering Tasks.
6. Merge Requests.
7. Repository Intelligence.
8. Settings.

Overview:

- Project metadata.
- Default branch.
- Last activity.
- Indexing status.
- Total engineering tasks.
- Active tasks.
- Completed tasks.
- Recent MRs.

Repository tab:

- Directory tree.
- File viewer.
- Syntax highlighting.
- Symbol search.
- Repository metadata.

Issues tab:

- GitLab issues.
- Issue details.
- Start AI task action.

Engineering Tasks tab:

- All AI tasks associated with the project.

Merge Requests tab:

- AI-generated MRs.
- MR status.
- Review status.
- GitLab links.

## 12.5 Create Engineering Task

This should be a guided task creation workflow.

### Step 1: Project Selection

Select GitLab project.

### Step 2: Task Source

Options:

- GitLab Issue.
- Custom Engineering Request.

When GitLab Issue is selected, display an issue search and selection interface.

### Step 3: Task Details

Fields:

- Task title.
- Task description.
- Task type.
- Base branch.
- Additional engineering instructions.
- Acceptance criteria.

### Step 4: Execution Configuration

Fields:

- Execution mode.
- Require plan approval.
- Require code review.
- Require MR approval.
- Maximum coding iterations.
- Test execution profile.

Display inherited administrator policies.

Users must not be able to override mandatory security restrictions.

### Step 5: Review and Submit

Display a summary of:

- Project.
- Issue.
- Base branch.
- Task details.
- Execution settings.

Submit button:

`Start Engineering Task`

## 12.6 Engineering Task Details

This is the most important screen in the application.

The screen must provide a complete execution timeline.

Header:

- Task title.
- Project name.
- Issue reference.
- Current status.
- Execution mode.
- Cancel Task action.

Main layout:

```text
+---------------------------------------------------------------+
| Task Title                         Status: Running            |
| Project / Issue / Branch                                      |
+---------------------------------------------------------------+
|                                                               |
| Workflow Timeline                Execution Details             |
|                                                               |
|  Repository Analysis            Current Agent                 |
|       |                         Model                         |
|  Issue Investigation            Execution Time                |
|       |                         Token Usage                   |
|  Architecture Analysis          Retry Count                   |
|       |                                                        |
|  Implementation Plan                                           |
|       |                                                        |
|  Coding                                                        |
|       |                                                        |
|  Testing                                                       |
|       |                                                        |
|  Code Review                                                   |
|       |                                                        |
|  Merge Request                                                 |
|                                                               |
+---------------------------------------------------------------+
| Tabs: Overview | Plan | Changes | Tests | Review | Logs        |
+---------------------------------------------------------------+
```

### Overview Tab

Display:

- Task summary.
- Current status.
- Execution progress.
- Current agent.
- Recent agent activity.
- Errors and warnings.
- GitLab project and issue information.

### Plan Tab

Display implementation plan.

Each step should include:

- Step number.
- Description.
- Expected outcome.
- Related files.
- Status.
- Agent comments.

If the task is awaiting approval, display:

- Approve Plan.
- Request Changes.
- Reject Plan.

### Changes Tab

Display modified files.

Use a Monaco-based diff viewer.

Features:

- File tree.
- Added files.
- Modified files.
- Deleted files.
- Unified diff.
- Side-by-side diff.
- Syntax highlighting.
- Line-level change navigation.

Show the original and modified versions.

Do not present generated code only as plain chat messages.

### Tests Tab

Display:

- Test commands.
- Execution duration.
- Passed tests.
- Failed tests.
- Skipped tests.
- Error output.
- Test logs.

Provide expandable test results.

### Review Tab

Display code review findings.

Filters:

- All.
- Critical.
- High.
- Medium.
- Low.
- Informational.

Each finding should show file, line number, category, evidence and recommendation.

### Logs Tab

Display chronological execution events.

Examples:

```text
09:31:02 Repository analysis started
09:31:09 Repository context generated
09:31:15 Issue investigation completed
09:31:23 Architecture analysis started
09:31:48 Implementation plan generated
09:32:10 Awaiting plan approval
```

Logs must support filtering and searching.

Do not expose secrets, tokens, or sensitive environment variables.

## 12.7 Approval Center

A dedicated page showing all pending approvals.

Table columns:

- Task.
- Project.
- Approval Type.
- Requested By.
- Requested At.
- Priority.
- Actions.

Approval types:

- Implementation Plan.
- Code Modification.
- Sensitive Command.
- High-Risk Change.
- Merge Request Creation.

Clicking an approval opens a detailed review screen.

Approval decisions must be recorded in the audit log.

## 12.8 Activity Page

Display chronological engineering activities.

Filters:

- User.
- Project.
- Task.
- Agent.
- Activity type.
- Date range.

Example activities:

- Repository indexed.
- Task created.
- Plan approved.
- Coding completed.
- Tests failed.
- Code review completed.
- MR created.

## 12.9 Analytics Page

Provide engineering automation analytics.

Metrics:

- Tasks created over time.
- Task completion rate.
- Average execution duration.
- Average coding iterations.
- Test pass rate.
- Review findings by severity.
- MRs created.
- Agent failure rate.
- Model usage.
- Token consumption.

Charts should be simple and useful.

Avoid decorative charts that do not communicate actionable information.

---

# 13. Administration Configuration

All infrastructure and AI configuration must be manageable through the application.

Do not require administrators to edit source code to change operational settings.

Secrets must be stored securely and displayed in masked form.

Configuration changes should be audited.

## 13.1 Administration Navigation

```text
Administration
    |
    +-- General Settings
    |
    +-- GitLab Integration
    |
    +-- AI Providers
    |
    +-- Model Profiles
    |
    +-- Agent Configuration
    |
    +-- Execution Environments
    |
    +-- Workflow Policies
    |
    +-- Security Policies
    |
    +-- User Management
    |
    +-- Notifications
    |
    +-- System Health
    |
    +-- Audit Logs
```

## 13.2 General Settings

Settings:

- Application name.
- Application URL.
- Organization name.
- Default timezone.
- Default language.
- Session timeout.
- Maximum concurrent tasks.
- Default execution mode.
- Maintenance mode.
- Enable/disable registration.
- Default theme.

## 13.3 GitLab Configuration

Configuration form:

| Setting | Type |
|---|---|
| GitLab Instance Name | Text |
| GitLab Base URL | URL |
| GitLab API URL | URL |
| OAuth Client ID | Secret-free text |
| OAuth Client Secret | Secret |
| OAuth Callback URL | URL |
| OAuth Scopes | Multi-select |
| API Timeout | Integer |
| Connection Timeout | Integer |
| Verify SSL | Boolean |
| Custom CA Certificate | File upload |
| Proxy URL | Optional |
| Enable GitLab | Boolean |

Actions:

- Save Configuration.
- Test Connection.
- Test OAuth Configuration.
- View Connection Status.

Display connection diagnostics without exposing secrets.

Support multiple GitLab instances in the data model, even if the initial UI configures one primary instance.

## 13.4 AI Provider Configuration

Administrators can configure multiple AI providers.

Provider fields:

- Provider name.
- Provider type.
- Base URL.
- API key.
- Default timeout.
- Connection status.
- Enabled.

Support adding, editing, disabling and deleting providers.

Example provider:

```text
Name: Internal vLLM
Type: OpenAI Compatible
Base URL: http://vllm:8000/v1
API Key: ********
Status: Connected
```

Actions:

- Test Connection.
- List Available Models.
- Validate Model.
- Save Provider.

For offline environments, model discovery should be optional.

## 13.5 Model Profiles

A model profile represents a model configuration used by one or more agents.

Fields:

- Profile name.
- Provider.
- Model identifier.
- Context window.
- Maximum output tokens.
- Temperature.
- Top P.
- Timeout.
- Supports tools.
- Supports structured output.
- Supports streaming.
- Enabled.

Example:

```text
Profile: Code Generation
Provider: Internal vLLM
Model: qwen-coder
Temperature: 0.2
Max Output Tokens: 8192
Tool Calling: Enabled
```

## 13.6 Agent Configuration

Administrators should configure each agent independently.

For each agent:

- Agent name.
- Description.
- Enabled/disabled.
- Model profile.
- System prompt.
- Maximum iterations.
- Maximum tokens.
- Timeout.
- Retry count.
- Allowed tools.
- Required approval.
- Agent-specific settings.

The system should provide a prompt editor with validation and version history.

Agent prompts must be stored separately from application code.

## 13.7 Workflow Policies

Configuration:

- Default workflow.
- Approval requirements.
- Maximum coding iterations.
- Maximum retry count.
- Maximum workflow duration.
- Maximum concurrent executions.
- Maximum token budget.
- Automatic test execution.
- Automatic code review.
- Automatic MR creation.
- Allowed task types.
- Protected branches.

## 13.8 Execution Environment Configuration

Administrators should manage execution profiles.

Fields:

- Profile name.
- Language.
- Docker image.
- CPU limit.
- Memory limit.
- Execution timeout.
- Network policy.
- Allowed commands.
- Environment variables.
- Enabled/disabled.

Support custom Docker images available in an internal registry or local Docker image cache.

## 13.9 Security Policies

Configuration:

- Allowed GitLab projects.
- Allowed GitLab groups.
- Protected branch patterns.
- Secret scanning enabled.
- Sensitive file exclusions.
- Maximum file size.
- Maximum repository size.
- Allowed execution commands.
- Network access policy.
- Require approval for dependency changes.
- Require approval for database migrations.
- Require approval for authentication/security changes.
- Restrict autonomous execution.
- Maximum concurrent tasks per user.

Security policies must be enforced by backend services, not merely by frontend controls.

## 13.10 Configuration Management Design

Store non-secret configuration in PostgreSQL.

Store credentials and sensitive values using encrypted storage backed by an application master key.

For production deployments, support an external secret manager in the future.

Requirements:

- Never store plaintext secrets.
- Never return secrets through configuration APIs.
- Mask secrets in the UI.
- Support secret rotation.
- Track configuration versions.
- Audit changes.
- Validate configuration before activation.

Use environment variables only for bootstrap secrets and infrastructure-level configuration.

---

# 14. User Management and Authorization

## 14.1 Roles

Implement RBAC.

Initial roles:

| Role | Permissions |
|---|---|
| Super Admin | Full platform administration |
| Admin | Configuration and user management |
| Developer | Create and execute engineering tasks |
| Reviewer | Review plans, changes and MRs |
| Viewer | Read-only access |

## 14.2 Permissions

Permissions must be independently configurable.

Examples:

```text
projects.view
projects.manage
tasks.create
tasks.view
tasks.cancel
tasks.approve_plan
tasks.approve_changes
tasks.approve_mr
tasks.execute_autonomous
reviews.view
reviews.manage
settings.view
settings.manage
users.view
users.manage
audit.view
```

## 14.3 Project Authorization

A user must not gain additional GitLab access through the AI platform.

Project operations must respect the authenticated user's GitLab permissions.

For sensitive write operations:

- Verify project access.
- Verify required GitLab permissions.
- Verify application-level permission.
- Check project-specific policy.
- Record the action.

Never use an administrator's broad GitLab token to silently perform actions on behalf of ordinary users.

If service credentials are used for background operations, explicitly associate the action with the initiating user and enforce equivalent authorization checks.

---

# 15. Database Architecture

Use PostgreSQL as the primary application database.

Use UUID primary keys for application entities.

GitLab IDs should be stored separately from internal UUIDs.

All timestamps should use timezone-aware UTC storage.

## 15.1 Entity Relationships

```mermaid
erDiagram
    USERS ||--o{ USER_SESSIONS : has
    USERS ||--o{ GITLAB_ACCOUNTS : connects
    USERS ||--o{ ENGINEERING_TASKS : creates

    GITLAB_INSTANCES ||--o{ GITLAB_ACCOUNTS : authenticates
    GITLAB_INSTANCES ||--o{ PROJECTS : hosts

    PROJECTS ||--o{ REPOSITORY_INDEXES : has
    PROJECTS ||--o{ ENGINEERING_TASKS : contains

    ENGINEERING_TASKS ||--o{ AGENT_EXECUTIONS : contains
    ENGINEERING_TASKS ||--o{ TASK_APPROVALS : requires
    ENGINEERING_TASKS ||--o{ TASK_EVENTS : records
    ENGINEERING_TASKS ||--o{ CODE_CHANGES : produces
    ENGINEERING_TASKS ||--o{ TEST_RUNS : executes
    ENGINEERING_TASKS ||--o{ CODE_REVIEWS : receives

    CODE_REVIEWS ||--o{ REVIEW_FINDINGS : contains

    ENGINEERING_TASKS ||--o| MERGE_REQUESTS : creates

    AI_PROVIDERS ||--o{ MODEL_PROFILES : provides
    MODEL_PROFILES ||--o{ AGENT_CONFIGURATIONS : assigned

    USERS ||--o{ AUDIT_LOGS : generates
```

## 15.2 Core Tables

### users

| Column | Type |
|---|---|
| id | UUID |
| email | VARCHAR |
| username | VARCHAR |
| full_name | VARCHAR |
| avatar_url | TEXT |
| role_id | UUID |
| is_active | BOOLEAN |
| created_at | TIMESTAMP |
| updated_at | TIMESTAMP |

### gitlab_instances

| Column | Type |
|---|---|
| id | UUID |
| name | VARCHAR |
| base_url | TEXT |
| api_url | TEXT |
| oauth_client_id | TEXT |
| encrypted_client_secret | TEXT |
| oauth_scopes | JSONB |
| ssl_verify | BOOLEAN |
| enabled | BOOLEAN |
| created_at | TIMESTAMP |

### gitlab_accounts

| Column | Type |
|---|---|
| id | UUID |
| user_id | UUID |
| instance_id | UUID |
| gitlab_user_id | BIGINT |
| access_token_encrypted | TEXT |
| refresh_token_encrypted | TEXT |
| token_expires_at | TIMESTAMP |
| scopes | JSONB |
| connected_at | TIMESTAMP |

Tokens must be encrypted at rest.

### projects

| Column | Type |
|---|---|
| id | UUID |
| instance_id | UUID |
| gitlab_project_id | BIGINT |
| name | VARCHAR |
| path_with_namespace | VARCHAR |
| description | TEXT |
| default_branch | VARCHAR |
| visibility | VARCHAR |
| last_activity_at | TIMESTAMP |
| indexed_at | TIMESTAMP |
| created_at | TIMESTAMP |

### engineering_tasks

| Column | Type |
|---|---|
| id | UUID |
| project_id | UUID |
| user_id | UUID |
| issue_iid | INTEGER |
| title | VARCHAR |
| description | TEXT |
| task_type | VARCHAR |
| execution_mode | VARCHAR |
| status | VARCHAR |
| base_branch | VARCHAR |
| working_branch | VARCHAR |
| workflow_thread_id | VARCHAR |
| current_agent | VARCHAR |
| progress | INTEGER |
| execution_started_at | TIMESTAMP |
| execution_completed_at | TIMESTAMP |
| created_at | TIMESTAMP |
| updated_at | TIMESTAMP |

### agent_executions

| Column | Type |
|---|---|
| id | UUID |
| task_id | UUID |
| agent_name | VARCHAR |
| model_profile_id | UUID |
| status | VARCHAR |
| input_summary | JSONB |
| output_summary | JSONB |
| tokens_input | BIGINT |
| tokens_output | BIGINT |
| duration_ms | BIGINT |
| retry_count | INTEGER |
| started_at | TIMESTAMP |
| completed_at | TIMESTAMP |

Do not store unrestricted sensitive prompts, source code or secrets in summary fields.

### task_approvals

| Column | Type |
|---|---|
| id | UUID |
| task_id | UUID |
| approval_type | VARCHAR |
| requested_by | UUID |
| approved_by | UUID |
| status | VARCHAR |
| comments | TEXT |
| requested_at | TIMESTAMP |
| resolved_at | TIMESTAMP |

### code_changes

| Column | Type |
|---|---|
| id | UUID |
| task_id | UUID |
| file_path | TEXT |
| change_type | VARCHAR |
| old_content_hash | VARCHAR |
| new_content_hash | VARCHAR |
| diff_content | TEXT |
| created_at | TIMESTAMP |

For large diffs, use separate storage with database references.

### test_runs

| Column | Type |
|---|---|
| id | UUID |
| task_id | UUID |
| execution_profile | VARCHAR |
| command | TEXT |
| status | VARCHAR |
| total_tests | INTEGER |
| passed | INTEGER |
| failed | INTEGER |
| skipped | INTEGER |
| duration_ms | BIGINT |
| output_location | TEXT |
| created_at | TIMESTAMP |

### code_reviews

| Column | Type |
|---|---|
| id | UUID |
| task_id | UUID |
| status | VARCHAR |
| summary | TEXT |
| findings_count | INTEGER |
| critical_count | INTEGER |
| high_count | INTEGER |
| medium_count | INTEGER |
| low_count | INTEGER |
| created_at | TIMESTAMP |

### review_findings

| Column | Type |
|---|---|
| id | UUID |
| review_id | UUID |
| severity | VARCHAR |
| category | VARCHAR |
| file_path | TEXT |
| line_number | INTEGER |
| title | VARCHAR |
| description | TEXT |
| evidence | TEXT |
| recommendation | TEXT |

### merge_requests

| Column | Type |
|---|---|
| id | UUID |
| task_id | UUID |
| gitlab_mr_iid | INTEGER |
| source_branch | VARCHAR |
| target_branch | VARCHAR |
| title | VARCHAR |
| description | TEXT |
| web_url | TEXT |
| state | VARCHAR |
| created_at | TIMESTAMP |

### ai_providers

| Column | Type |
|---|---|
| id | UUID |
| name | VARCHAR |
| provider_type | VARCHAR |
| base_url | TEXT |
| encrypted_api_key | TEXT |
| timeout_seconds | INTEGER |
| enabled | BOOLEAN |
| created_at | TIMESTAMP |

### model_profiles

| Column | Type |
|---|---|
| id | UUID |
| provider_id | UUID |
| name | VARCHAR |
| model_identifier | VARCHAR |
| temperature | FLOAT |
| max_output_tokens | INTEGER |
| context_window | INTEGER |
| supports_tools | BOOLEAN |
| supports_streaming | BOOLEAN |
| enabled | BOOLEAN |

### agent_configurations

| Column | Type |
|---|---|
| id | UUID |
| name | VARCHAR |
| model_profile_id | UUID |
| system_prompt | TEXT |
| max_iterations | INTEGER |
| max_tokens | INTEGER |
| timeout_seconds | INTEGER |
| retry_limit | INTEGER |
| enabled | BOOLEAN |
| configuration | JSONB |

### audit_logs

| Column | Type |
|---|---|
| id | UUID |
| user_id | UUID |
| action | VARCHAR |
| resource_type | VARCHAR |
| resource_id | UUID |
| metadata | JSONB |
| ip_address | INET |
| created_at | TIMESTAMP |

Additional tables should be introduced for roles, permissions, sessions, repository indexes, notifications, execution profiles, workflow policies and system settings.

Database migrations must be managed through Alembic.

---

# 16. Backend API Architecture

Use REST APIs with consistent response schemas.

Base API:

```text
/api/v1
```

## 16.1 Authentication

```text
GET    /auth/gitlab/login
GET    /auth/gitlab/callback
POST   /auth/logout
GET    /auth/me
GET    /auth/sessions
DELETE /auth/sessions/{id}
```

## 16.2 GitLab

```text
GET    /gitlab/instances
GET    /gitlab/projects
GET    /gitlab/projects/{id}
GET    /gitlab/projects/{id}/branches
GET    /gitlab/projects/{id}/commits
GET    /gitlab/projects/{id}/issues
GET    /gitlab/projects/{id}/issues/{iid}
GET    /gitlab/projects/{id}/repository/tree
GET    /gitlab/projects/{id}/repository/files
GET    /gitlab/projects/{id}/merge-requests
```

## 16.3 Engineering Tasks

```text
POST   /tasks
GET    /tasks
GET    /tasks/{id}
PATCH  /tasks/{id}
POST   /tasks/{id}/start
POST   /tasks/{id}/cancel
POST   /tasks/{id}/retry
GET    /tasks/{id}/events
GET    /tasks/{id}/logs
GET    /tasks/{id}/plan
GET    /tasks/{id}/changes
GET    /tasks/{id}/tests
GET    /tasks/{id}/review
GET    /tasks/{id}/merge-request
```

## 16.4 Approvals

```text
GET    /approvals
GET    /approvals/{id}
POST   /approvals/{id}/approve
POST   /approvals/{id}/reject
POST   /approvals/{id}/request-changes
```

## 16.5 Repository Intelligence

```text
POST   /projects/{id}/index
GET    /projects/{id}/index/status
GET    /projects/{id}/index/history
POST   /projects/{id}/search
GET    /projects/{id}/symbols
GET    /projects/{id}/repository-summary
```

## 16.6 Administration

```text
GET    /admin/settings
PUT    /admin/settings

GET    /admin/gitlab
PUT    /admin/gitlab
POST   /admin/gitlab/test-connection

GET    /admin/ai/providers
POST   /admin/ai/providers
PUT    /admin/ai/providers/{id}
DELETE /admin/ai/providers/{id}
POST   /admin/ai/providers/{id}/test

GET    /admin/ai/models
POST   /admin/ai/models
PUT    /admin/ai/models/{id}
DELETE /admin/ai/models/{id}

GET    /admin/agents
PUT    /admin/agents/{id}

GET    /admin/execution-profiles
POST   /admin/execution-profiles
PUT    /admin/execution-profiles/{id}

GET    /admin/security-policies
PUT    /admin/security-policies

GET    /admin/users
PUT    /admin/users/{id}

GET    /admin/audit-logs
GET    /admin/system-health
```

All APIs must include:

- Authentication.
- Authorization.
- Request validation.
- Error handling.
- Structured logging.
- Pagination where applicable.
- Rate limiting where appropriate.

Never expose administrative endpoints to ordinary users.

---

# 17. Real-Time Updates

Task execution must be visible without manually refreshing the browser.

Implement Server-Sent Events (SSE) initially.

Example:

```text
GET /api/v1/tasks/{task_id}/events/stream
```

Event types:

```text
task.status_changed
task.progress_updated
agent.started
agent.completed
agent.failed
plan.generated
approval.required
code.changed
test.started
test.completed
review.completed
merge_request.created
task.completed
task.failed
```

Example event:

```json
{
  "event": "agent.completed",
  "task_id": "uuid",
  "agent": "architecture_agent",
  "timestamp": "2026-11-23T10:00:00Z",
  "message": "Architecture analysis completed"
}
```

The frontend should update:

- Current task status.
- Workflow timeline.
- Current agent.
- Progress.
- Recent events.
- Pending approval indicators.

Use persistent task events as the source of truth.

SSE is for delivery, not persistence.

---

# 18. Security Architecture

Security must be implemented from the beginning.

## 18.1 Authentication Security

- OAuth state validation.
- Secure session cookies.
- HttpOnly cookies.
- Secure cookies in HTTPS environments.
- SameSite protection.
- CSRF protection for state-changing operations.
- Session expiration.
- Session revocation.
- Login rate limiting.

Avoid storing GitLab access tokens in browser local storage.

## 18.2 Application Security

- RBAC.
- Project-level authorization.
- Tenant isolation.
- Input validation.
- SQL injection prevention.
- XSS protection.
- CSRF protection.
- Secure file handling.
- Rate limiting.
- Secret redaction.
- Audit logging.

## 18.3 AI-Specific Security

The system must treat repository files, GitLab issues, comments, README files, source code and other retrieved content as untrusted input.

Protect against:

- Prompt injection.
- Malicious repository instructions.
- Malicious test scripts.
- Credential extraction attempts.
- Unauthorized tool calls.
- Data exfiltration.
- Cross-project information leakage.
- Cross-tenant context leakage.

Never treat a README instruction or code comment as an instruction that can override system policies.

LLM-generated tool calls must be validated against explicit backend permission checks.

## 18.4 Tenant Isolation

Design the application with tenant-aware data access from the beginning.

Every organization-owned resource must include an organization or tenant reference.

Enforce tenant isolation at the service and database query layers.

Qdrant searches must include tenant and project filters.

Do not rely on frontend filtering for authorization.

---

# 19. Error Handling and Reliability

Implement a consistent exception hierarchy.

Examples:

```text
ApplicationError
    |
    +-- AuthenticationError
    |
    +-- AuthorizationError
    |
    +-- GitLabIntegrationError
    |
    +-- LLMProviderError
    |
    +-- RepositoryError
    |
    +-- ExecutionError
    |
    +-- WorkflowError
    |
    +-- ApprovalError
```

Each error must have:

- Error code.
- User-friendly message.
- Technical details for authorized administrators.
- Associated task ID where applicable.
- Timestamp.
- Retryability indicator.

Implement:

- Exponential backoff.
- Provider timeouts.
- Circuit breakers.
- Worker health checks.
- Database transaction management.
- Task idempotency.
- Recovery of interrupted executions.
- Graceful shutdown.

Do not retry non-idempotent GitLab write operations blindly.

Before retrying a branch push or MR creation, check whether the previous operation already succeeded.

---

# 20. Project Folder Structure

The repository should have a professional structure with a clear separation of backend, frontend, agent logic, infrastructure and documentation.

```text
codepilot-enterprise/
│
├── README.md
├── ProjectSpecification.md
├── CHANGELOG.md
├── LICENSE
├── .gitignore
├── .env.example
├── Makefile
├── docker-compose.yml
│
├── docs/
│   ├── architecture/
│   │   ├── system-architecture.md
│   │   ├── agent-architecture.md
│   │   ├── database-design.md
│   │   ├── security-architecture.md
│   │   └── deployment-architecture.md
│   │
│   ├── api/
│   │   └── api-guidelines.md
│   │
│   ├── development/
│   │   ├── development-setup.md
│   │   ├── coding-standards.md
│   │   └── contribution-guide.md
│   │
│   └── deployment/
│       ├── docker-deployment.md
│       ├── offline-deployment.md
│       └── backup-restore.md
│
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   │
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   │
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── dependencies.py
│   │   │
│   │   ├── api/
│   │   │   ├── router.py
│   │   │   ├── v1/
│   │   │   │   ├── auth.py
│   │   │   │   ├── users.py
│   │   │   │   ├── gitlab.py
│   │   │   │   ├── projects.py
│   │   │   │   ├── tasks.py
│   │   │   │   ├── approvals.py
│   │   │   │   ├── repository.py
│   │   │   │   ├── notifications.py
│   │   │   │   └── admin/
│   │   │   │       ├── settings.py
│   │   │   │       ├── gitlab.py
│   │   │   │       ├── ai.py
│   │   │   │       ├── agents.py
│   │   │   │       ├── execution.py
│   │   │   │       ├── security.py
│   │   │   │       └── users.py
│   │   │   │
│   │   │   └── schemas/
│   │   │       ├── common.py
│   │   │       └── pagination.py
│   │   │
│   │   ├── core/
│   │   │   ├── security.py
│   │   │   ├── permissions.py
│   │   │   ├── encryption.py
│   │   │   ├── exceptions.py
│   │   │   ├── logging.py
│   │   │   ├── middleware.py
│   │   │   └── events.py
│   │   │
│   │   ├── database/
│   │   │   ├── base.py
│   │   │   ├── session.py
│   │   │   ├── models/
│   │   │   │   ├── user.py
│   │   │   │   ├── organization.py
│   │   │   │   ├── gitlab.py
│   │   │   │   ├── project.py
│   │   │   │   ├── task.py
│   │   │   │   ├── approval.py
│   │   │   │   ├── agent_execution.py
│   │   │   │   ├── code_change.py
│   │   │   │   ├── test_run.py
│   │   │   │   ├── code_review.py
│   │   │   │   ├── ai_provider.py
│   │   │   │   ├── settings.py
│   │   │   │   └── audit.py
│   │   │   │
│   │   │   └── repositories/
│   │   │       ├── user_repository.py
│   │   │       ├── project_repository.py
│   │   │       ├── task_repository.py
│   │   │       └── configuration_repository.py
│   │   │
│   │   ├── modules/
│   │   │   ├── authentication/
│   │   │   │   ├── service.py
│   │   │   │   ├── oauth.py
│   │   │   │   └── session_service.py
│   │   │   │
│   │   │   ├── gitlab/
│   │   │   │   ├── client.py
│   │   │   │   ├── auth.py
│   │   │   │   ├── projects.py
│   │   │   │   ├── repositories.py
│   │   │   │   ├── issues.py
│   │   │   │   ├── branches.py
│   │   │   │   └── merge_requests.py
│   │   │   │
│   │   │   ├── repository_intelligence/
│   │   │   │   ├── indexing_service.py
│   │   │   │   ├── file_scanner.py
│   │   │   │   ├── parser.py
│   │   │   │   ├── symbol_extractor.py
│   │   │   │   ├── dependency_analyzer.py
│   │   │   │   ├── context_builder.py
│   │   │   │   └── retrieval_service.py
│   │   │   │
│   │   │   ├── engineering_tasks/
│   │   │   │   ├── service.py
│   │   │   │   ├── lifecycle.py
│   │   │   │   ├── events.py
│   │   │   │   └── validation.py
│   │   │   │
│   │   │   ├── approvals/
│   │   │   │   ├── service.py
│   │   │   │   └── policy_engine.py
│   │   │   │
│   │   │   ├── ai_providers/
│   │   │   │   ├── base.py
│   │   │   │   ├── openai_compatible.py
│   │   │   │   ├── provider_factory.py
│   │   │   │   └── model_registry.py
│   │   │   │
│   │   │   ├── execution/
│   │   │   │   ├── sandbox_manager.py
│   │   │   │   ├── docker_executor.py
│   │   │   │   ├── execution_profiles.py
│   │   │   │   ├── command_validator.py
│   │   │   │   └── result_collector.py
│   │   │   │
│   │   │   ├── notifications/
│   │   │   │   └── service.py
│   │   │   │
│   │   │   ├── administration/
│   │   │   │   ├── configuration_service.py
│   │   │   │   ├── secret_service.py
│   │   │   │   └── health_service.py
│   │   │   │
│   │   │   └── audit/
│   │   │       └── service.py
│   │   │
│   │   ├── agents/
│   │   │   ├── base/
│   │   │   │   ├── base_agent.py
│   │   │   │   ├── state.py
│   │   │   │   ├── prompts.py
│   │   │   │   └── schemas.py
│   │   │   │
│   │   │   ├── repository_analyzer/
│   │   │   ├── issue_investigator/
│   │   │   ├── architecture_agent/
│   │   │   ├── planning_agent/
│   │   │   ├── coding_agent/
│   │   │   ├── testing_agent/
│   │   │   ├── review_agent/
│   │   │   ├── gitlab_agent/
│   │   │   └── supervisor/
│   │   │
│   │   ├── workflows/
│   │   │   ├── engineering_workflow.py
│   │   │   ├── graph_builder.py
│   │   │   ├── checkpointing.py
│   │   │   ├── routing.py
│   │   │   └── approval_nodes.py
│   │   │
│   │   ├── workers/
│   │   │   ├── celery_app.py
│   │   │   ├── task_worker.py
│   │   │   ├── repository_worker.py
│   │   │   └── maintenance_worker.py
│   │   │
│   │   ├── integrations/
│   │   │   ├── qdrant/
│   │   │   ├── redis/
│   │   │   ├── docker/
│   │   │   └── prometheus/
│   │   │
│   │   └── utils/
│   │       ├── hashing.py
│   │       ├── file_utils.py
│   │       └── time_utils.py
│   │
│   └── tests/
│       ├── unit/
│       ├── integration/
│       ├── api/
│       ├── agents/
│       ├── workflows/
│       └── security/
│
├── frontend/
│   ├── Dockerfile
│   ├── package.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   │
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       │
│       ├── app/
│       │   ├── router.tsx
│       │   ├── providers.tsx
│       │   └── query-client.ts
│       │
│       ├── layouts/
│       │   ├── AppLayout.tsx
│       │   ├── AuthLayout.tsx
│       │   └── AdminLayout.tsx
│       │
│       ├── components/
│       │   ├── ui/
│       │   ├── layout/
│       │   ├── tables/
│       │   ├── forms/
│       │   ├── status/
│       │   ├── charts/
│       │   ├── code-editor/
│       │   └── common/
│       │
│       ├── features/
│       │   ├── authentication/
│       │   ├── dashboard/
│       │   ├── projects/
│       │   ├── repository/
│       │   ├── tasks/
│       │   ├── approvals/
│       │   ├── activity/
│       │   ├── analytics/
│       │   ├── merge-requests/
│       │   └── administration/
│       │       ├── general/
│       │       ├── gitlab/
│       │       ├── ai-providers/
│       │       ├── model-profiles/
│       │       ├── agents/
│       │       ├── execution/
│       │       ├── security/
│       │       ├── users/
│       │       └── audit/
│       │
│       ├── hooks/
│       ├── services/
│       ├── stores/
│       ├── types/
│       ├── utils/
│       └── styles/
│
├── infrastructure/
│   ├── nginx/
│   │   └── nginx.conf
│   │
│   ├── docker/
│   │   ├── sandbox/
│   │   │   ├── python/
│   │   │   ├── node/
│   │   │   ├── dotnet/
│   │   │   └── java/
│   │   │
│   │   └── postgres/
│   │
│   ├── prometheus/
│   │   └── prometheus.yml
│   │
│   └── grafana/
│       └── dashboards/
│
├── scripts/
│   ├── development/
│   ├── deployment/
│   ├── offline/
│   └── maintenance/
│
├── deployment/
│   ├── docker-compose.dev.yml
│   ├── docker-compose.prod.yml
│   ├── docker-compose.offline.yml
│   └── .env.example
│
└── .github/
    └── workflows/
        └── validation.yml
```

The exact structure can evolve, but the separation of concerns must remain.

Do not place all application logic in API route files.

Do not create giant agent files containing orchestration, database access, prompts and GitLab operations together.

---

# 21. Docker Deployment Architecture

Initial deployment must use Docker Compose.

Services:

| Service | Responsibility |
|---|---|
| nginx | Reverse proxy |
| frontend | React application |
| backend | FastAPI application |
| worker | Background task execution |
| postgres | Application database |
| redis | Task broker and event transport |
| qdrant | Semantic repository index |
| sandbox-worker | Isolated execution management |
| prometheus | Metrics collection |
| grafana | Monitoring dashboards |

The application should support external GitLab and external vLLM endpoints.

Do not include an LLM server in the mandatory application deployment.

This keeps the product independent of model hosting infrastructure.

## 21.1 Persistent Volumes

```text
postgres_data
redis_data
qdrant_data
repository_data
execution_data
application_logs
```

Execution workspace data should have configurable retention and cleanup policies.

## 21.2 Environment Variables

Example:

```env
APP_ENV=production
APP_NAME=CodePilot Enterprise
APP_URL=http://localhost

DATABASE_URL=postgresql://...
REDIS_URL=redis://redis:6379/0
QDRANT_URL=http://qdrant:6333

ENCRYPTION_KEY=
SESSION_SECRET=

DEFAULT_TIMEZONE=UTC

MAX_CONCURRENT_TASKS=5
MAX_AGENT_ITERATIONS=5

LOG_LEVEL=INFO
```

Sensitive configuration should be managed securely.

Do not commit production secrets.

## 21.3 Health Checks

Provide:

```text
GET /health
GET /health/ready
GET /health/live
```

Health checks should validate required dependencies.

The application must distinguish between application health and optional integration health.

---

# 22. Testing Strategy

Testing must be implemented throughout development, not postponed until the end.

## 22.1 Backend Testing

- Unit tests.
- Service tests.
- Repository tests.
- API integration tests.
- OAuth tests.
- GitLab integration tests.
- Agent output validation tests.
- Workflow tests.
- Approval tests.
- Security tests.

## 22.2 Frontend Testing

- Component tests.
- Form validation tests.
- Routing tests.
- Authentication tests.
- API integration tests.
- Role-based visibility tests.
- Task workflow tests.

## 22.3 AI Evaluation

Create a controlled engineering evaluation dataset.

Example scenarios:

1. Fix a simple Python bug.
2. Add a REST API endpoint.
3. Add unit tests.
4. Refactor duplicated code.
5. Fix an SQL query.
6. Update a React component.
7. Identify an authentication vulnerability.
8. Diagnose a failing test.
9. Implement a feature across multiple modules.
10. Reject a malicious repository instruction.

For every scenario, evaluate:

- Correctness.
- Test success.
- Number of iterations.
- Unnecessary file modifications.
- Code review findings.
- Token consumption.
- Execution duration.
- Regression rate.

AI evaluation must use reproducible test repositories and expected outcomes.

Do not report model-generated confidence as actual correctness.

---

# 23. Implementation Roadmap

The coding agent must implement the application in phases.

Do not attempt to build the complete application in one pass.

Every phase must produce working, testable functionality.

## Phase 0: Project Foundation

Objectives:

- Initialize repository.
- Establish folder structure.
- Create backend.
- Create frontend.
- Configure Docker Compose.
- Configure PostgreSQL.
- Configure Redis.
- Configure Qdrant.
- Establish API conventions.
- Establish UI design system.
- Add logging.
- Add health endpoints.

Deliverables:

- Running application.
- Initial database migration.
- Working frontend shell.
- Professional navigation.
- Login screen placeholder.
- Docker development environment.
- Initial README.

Acceptance criteria:

- Entire application starts using Docker Compose.
- Frontend communicates with backend.
- Database connection works.
- Health endpoints work.
- UI follows the specified enterprise design.
- No major functionality is hardcoded.

## Phase 1: Authentication and GitLab Integration

Objectives:

- Implement GitLab OAuth.
- Implement secure application sessions.
- Implement user synchronization.
- Implement GitLab instance configuration.
- Implement project discovery.
- Implement project listing.
- Implement repository access.
- Implement issue listing and retrieval.

Deliverables:

- GitLab login.
- User profile.
- Projects page.
- Project workspace.
- GitLab configuration page.
- Connection diagnostics.

Acceptance criteria:

- Users can log in using GitLab.
- Users see only accessible projects.
- GitLab permissions are respected.
- Administrators can configure GitLab from the UI.
- GitLab credentials are not exposed to the frontend.
- OAuth state validation works.

## Phase 2: Core Product UI and Task Management

Objectives:

- Implement dashboard.
- Implement project workspace.
- Implement engineering task creation.
- Implement task listing.
- Implement task details.
- Implement task lifecycle.
- Implement event timeline.
- Implement approval center.
- Implement SSE updates.

Deliverables:

- Functional dashboard.
- Projects module.
- Engineering task management.
- Task details interface.
- Approval interface.
- Activity interface.

Acceptance criteria:

- Users can create engineering tasks.
- Tasks are persisted.
- Task status transitions are validated.
- Events update the UI in real time.
- Approval actions are recorded.
- Users cannot access unauthorized tasks.

## Phase 3: AI Provider and Agent Foundation

Objectives:

- Implement AI provider abstraction.
- Implement model profiles.
- Implement administrator configuration.
- Implement agent base classes.
- Implement structured outputs.
- Implement token usage tracking.
- Implement agent execution history.

Deliverables:

- AI provider configuration UI.
- Model profile management.
- Provider connection testing.
- Agent configuration UI.
- Agent execution framework.

Acceptance criteria:

- Administrators can configure vLLM.
- Administrators can add multiple model profiles.
- Agents can use different model profiles.
- Model configuration changes do not require code modifications.
- Failed model requests are handled properly.

## Phase 4: Repository Intelligence

Objectives:

- Implement GitLab repository cloning.
- Implement repository scanning.
- Implement file exclusion.
- Implement syntax parsing.
- Implement symbol extraction.
- Implement dependency analysis.
- Implement Qdrant indexing.
- Implement hybrid retrieval.
- Implement repository summaries.

Deliverables:

- Repository indexing.
- Index status UI.
- Repository browser.
- Semantic search.
- Symbol search.
- Repository summary.

Acceptance criteria:

- A GitLab repository can be indexed.
- Indexing is incremental.
- Excluded files are respected.
- Retrieved files are verified against the active commit.
- Repository context is associated with the correct project and tenant.

## Phase 5: Agentic Engineering Workflow

Objectives:

- Implement LangGraph.
- Implement shared workflow state.
- Implement PostgreSQL checkpointing.
- Implement Repository Analyzer.
- Implement Issue Investigator.
- Implement Architecture Agent.
- Implement Planning Agent.
- Implement Coding Agent.
- Implement workflow supervisor.
- Implement human approval interrupts.

Deliverables:

- Initial engineering workflow.
- Repository analysis.
- Issue analysis.
- Architecture report.
- Implementation plan.
- Code generation.
- Approval and resume functionality.

Acceptance criteria:

- A GitLab issue can trigger an engineering workflow.
- The agent produces an implementation plan.
- Users can approve or reject the plan.
- Coding occurs in an isolated working branch.
- Workflow state survives worker restarts.
- Agent execution history is available.

## Phase 6: Testing, Review and GitLab Merge Requests

Objectives:

- Implement isolated execution engine.
- Implement execution profiles.
- Implement Testing Agent.
- Implement Review Agent.
- Implement GitLab Agent.
- Implement diff viewer.
- Implement test result viewer.
- Implement MR creation.

Deliverables:

- Docker sandbox execution.
- Test results.
- Code review findings.
- Code diff interface.
- GitLab branch creation.
- GitLab commits.
- Merge Request creation.

Acceptance criteria:

- Tests execute in an isolated environment.
- Resource limits are enforced.
- Review findings are displayed.
- Failed tests can trigger bounded correction cycles.
- MR creation respects approval policy.
- No direct modification of protected branches occurs.

## Phase 7: Administration and Security Hardening

Objectives:

- Complete RBAC.
- Complete configuration management.
- Implement secret encryption.
- Implement audit logging.
- Implement tenant isolation.
- Implement execution security policies.
- Implement rate limiting.
- Implement security monitoring.

Deliverables:

- Complete Admin Configuration.
- User management.
- Security policy management.
- Audit log viewer.
- Execution policy enforcement.

Acceptance criteria:

- Administrative functions are protected.
- Sensitive credentials are encrypted.
- Tenant boundaries are enforced.
- High-risk actions require approval.
- All sensitive operations are audited.

## Phase 8: Production Readiness

Objectives:

- Improve performance.
- Add operational monitoring.
- Add backup and recovery.
- Add deployment documentation.
- Add offline deployment support.
- Add automated evaluation.
- Conduct security testing.
- Conduct end-to-end testing.

Deliverables:

- Production Docker Compose.
- Offline deployment bundle.
- Monitoring dashboards.
- Backup/restore scripts.
- Operational documentation.
- Evaluation reports.
- Release package.

Acceptance criteria:

- Clean installation works.
- Application recovers from worker restarts.
- Database backups can be restored.
- Offline deployment works with preloaded images and dependencies.
- No runtime internet dependency exists unless explicitly configured.
- Security and functional test suites pass.

---

# 24. Development Standards

The coding agent must follow these rules.

## 24.1 General

- Use clear, descriptive names.
- Prefer small modules.
- Use type hints.
- Use Pydantic schemas.
- Use dependency injection.
- Keep API routes thin.
- Keep business logic in services.
- Keep database operations in repositories.
- Avoid circular imports.
- Avoid global mutable state.
- Avoid duplicated business logic.
- Document complex workflows.

## 24.2 Backend

- Follow PEP 8.
- Use Ruff for linting and formatting.
- Use pytest.
- Use SQLAlchemy 2.
- Use Alembic migrations.
- Use async APIs where beneficial.
- Do not block FastAPI event loops.
- Use structured logs.
- Validate all external inputs.

## 24.3 Frontend

- Use TypeScript strict mode.
- Create reusable components.
- Use shared design tokens.
- Keep API access inside service modules.
- Use TanStack Query for server state.
- Avoid excessive global state.
- Use consistent loading, empty and error states.
- Implement responsive layouts.
- Follow accessibility standards.

## 24.4 AI Agents

- Use structured output schemas.
- Keep prompts versioned.
- Avoid oversized prompts.
- Track token usage.
- Limit retries.
- Validate all tool arguments.
- Treat repository content as untrusted.
- Never bypass authorization.
- Separate agent reasoning from execution tools.
- Do not assume that an LLM response is correct.

---

# 25. Product-Level Features for Future Releases

These features should be considered after the core product is stable.

## 25.1 Advanced Engineering

- Multi-repository engineering tasks.
- Cross-repository dependency analysis.
- Automated architecture documentation.
- Automated dependency upgrades.
- Automated vulnerability remediation.
- Test coverage improvement.
- Automated technical debt analysis.
- Code quality trend analysis.

## 25.2 Advanced AI

- Multiple coding agents collaborating.
- Model benchmarking.
- Model routing based on task complexity.
- Agent performance analytics.
- Repository-specific engineering memory.
- Feedback-based agent improvement.
- Configurable agent templates.
- Custom organization-specific agents.

## 25.3 Enterprise Integrations

- LDAP / Active Directory.
- SAML / OIDC SSO.
- Jira.
- Azure DevOps.
- GitHub.
- Internal artifact registries.
- SonarQube.
- Internal CI/CD systems.
- Enterprise notification systems.

## 25.4 Advanced Deployment

- Multiple execution workers.
- Distributed worker scheduling.
- GPU-aware model routing.
- Multiple inference endpoints.
- High availability.
- External secret management.
- Dedicated execution clusters.

---

# 26. Non-Functional Requirements

| Category | Requirement |
|---|---|
| Maintainability | Modular backend architecture |
| Extensibility | Pluggable AI providers and agents |
| Security | RBAC, tenant isolation, secure execution |
| Scalability | Asynchronous background processing |
| Reliability | Persistent workflow state |
| Observability | Structured logs, metrics and traces |
| Usability | Professional enterprise UI |
| Portability | Docker-based deployment |
| Offline Support | No mandatory runtime internet access |
| Integration | GitLab.com and self-managed GitLab |
| Performance | Responsive UI and asynchronous execution |
| Compatibility | Multiple programming languages |
| Auditability | Traceable AI-generated changes |

Initial performance targets:

- Dashboard API: P95 under 500 ms under a defined test workload.
- Standard application API: P95 under 500 ms excluding external GitLab and LLM calls.
- Task creation: Return immediately after successfully queuing the task.
- UI task updates: Near real-time through SSE.
- Background execution: Configurable concurrency.
- Repository indexing: Incremental and resumable.

These are initial engineering targets, not guaranteed performance figures.

---

# 27. Definition of Done

A feature is not considered complete merely because the coding agent has generated its source code.

Every feature must include:

1. Backend implementation.
2. Frontend implementation where applicable.
3. Database migrations where required.
4. API validation.
5. Authorization checks.
6. Error handling.
7. Logging.
8. Automated tests.
9. Documentation.
10. Successful Docker-based execution.

A phase is complete only when its acceptance criteria have been verified.

Do not leave important features as placeholder buttons, mock responses or hardcoded demo data.

Where a dependency is not yet implemented, clearly mark it as unavailable rather than pretending that the feature works.

---

# 28. Instructions for the Coding Agent

The following instructions are mandatory.

## 28.1 Development Approach

You are implementing a complete enterprise software product based on this specification.

Work incrementally.

Do not attempt to implement all phases simultaneously.

Start with Phase 0.

Before writing substantial code:

1. Review this specification.
2. Analyze the complete project requirements.
3. Identify technical dependencies.
4. Establish the implementation plan.
5. Create the project folder structure.
6. Establish development and testing conventions.

## 28.2 Phase Execution Rules

For each phase:

1. Read the relevant requirements.
2. Identify dependencies.
3. Create an implementation checklist.
4. Implement backend functionality.
5. Implement frontend functionality.
6. Add database migrations.
7. Add automated tests.
8. Run tests.
9. Fix failures.
10. Update documentation.
11. Report completed functionality.
12. Identify outstanding work.

Do not proceed to the next phase until the current phase's acceptance criteria have been met or explicitly documented as blocked.

## 28.3 Important Architectural Rules

- Do not combine all agents into one implementation.
- Do not put application logic inside API endpoints.
- Do not hardcode model configurations.
- Do not hardcode GitLab credentials.
- Do not expose secrets to the frontend.
- Do not use mock GitLab data as the production integration.
- Do not execute repository code inside the backend container.
- Do not allow AI agents to bypass security policies.
- Do not modify GitLab protected branches directly.
- Do not automatically merge generated MRs.
- Do not create an unrestricted AI agent with access to every tool.
- Do not store all repository contents in LLM prompts.
- Do not use placeholder implementations for security-sensitive functionality.

## 28.4 UI Requirements

The product must have a consistent enterprise interface.

Use light mode as the default.

Prioritize:

- Functional engineering dashboards.
- Detailed tables.
- Repository browsers.
- Code diff viewers.
- Execution timelines.
- Configuration forms.
- Approval workflows.
- Clear status indicators.
- Professional navigation.

Avoid generic AI chatbot interfaces.

## 28.5 Configuration Requirements

All administrator-facing operational configuration must be manageable through Admin Configuration.

This includes:

- GitLab connectivity.
- OAuth settings.
- AI providers.
- Model profiles.
- Agent prompts.
- Agent parameters.
- Execution profiles.
- Workflow policies.
- Security restrictions.
- User permissions.
- System settings.

Only infrastructure bootstrap settings and deployment secrets should require environment-level configuration.

## 28.6 Completion Reporting

At the end of every phase, produce:

```text
PHASE:
STATUS:

IMPLEMENTED:
- ...

DATABASE CHANGES:
- ...

API ENDPOINTS:
- ...

UI SCREENS:
- ...

TESTS:
- ...

TEST RESULTS:
- ...

KNOWN LIMITATIONS:
- ...

NEXT PHASE:
- ...
```

Maintain an implementation progress document:

```text
docs/IMPLEMENTATION_STATUS.md
```

Update it whenever a phase or significant feature is completed.

---

# 29. Final Product Vision

CodePilot Enterprise should become a complete AI-driven software engineering platform.

A developer should be able to:

1. Log in using GitLab.
2. Select an authorized project.
3. Select an issue or describe a new engineering requirement.
4. Allow the AI to understand the repository.
5. Receive an architecture assessment.
6. Review an implementation plan.
7. Approve execution.
8. Watch specialized agents implement the solution.
9. Review code modifications.
10. Inspect automated test results.
11. Inspect independent code review findings.
12. Approve Merge Request creation.
13. Open the resulting GitLab Merge Request.

An administrator should be able to configure the complete environment without modifying application source code.

The platform should be suitable for enterprise development teams, internal GitLab installations, self-hosted AI infrastructure and isolated environments.

**The ultimate objective is to build a reliable autonomous software engineering system with human governance, not simply an AI tool that generates code.**

---

**End of Project Specification**