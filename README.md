<div align="center">

<img src="docs/assets/logo.svg" alt="CodePilot Enterprise" width="96" height="96">

# CodePilot Enterprise

**Autonomous engineering, under human governance.**

A self-hosted AI engineering platform for GitLab. It turns issues into reviewed, tested merge requests,<br>
using your own LLM, your own GitLab and your own infrastructure.

<br>

<!-- Badges are stored in docs/assets/badges (generated with shields.io) so they never depend on an external
     service. Regenerate version.svg when VERSION changes. -->
![version](docs/assets/badges/version.svg)
![docker](docs/assets/badges/docker.svg)
![python](docs/assets/badges/python.svg)
![FastAPI](docs/assets/badges/fastapi.svg)
![LangGraph](docs/assets/badges/langgraph.svg)
![React](docs/assets/badges/react.svg)
![TypeScript](docs/assets/badges/typescript.svg)
![PostgreSQL](docs/assets/badges/postgresql.svg)
![GitLab](docs/assets/badges/gitlab.svg)
![self-hosted](docs/assets/badges/self-hosted.svg)
![air-gapped](docs/assets/badges/air-gapped.svg)
[![license](docs/assets/badges/license.svg)](LICENSE)

[Features](#features) · [How it works](#how-it-works) · [Screenshots](#screenshots) · [Architecture](#architecture) · [Quick start](#quick-start) · [Documentation](#documentation)

</div>

---

## Why CodePilot

AI coding assistants are useful to individuals, but most organizations cannot let them loose on production repositories. The common obstacles:
- Code and prompts must not leave the network.
- Every change needs an accountable human.
- Generated code must never run on shared infrastructure.
- Access must follow the permissions people already have in GitLab.

CodePilot is built around those constraints:

- **Your model, your network.** Agents use your own OpenAI-compatible endpoint, such as vLLM. Nothing is sent to an outside AI service.
- **Your GitLab permissions.** Every GitLab call uses the signed-in user's own OAuth token. There is no shared admin token.
- **Humans decide.** Plans, high-risk changes and merge requests wait for approval, and every decision is audited.
- **Isolated execution.** Generated code and tests run only in throw-away sandbox containers.
- **Air-gap ready.** One offline bundle installs CodePilot without internet access. At runtime it needs nothing from the internet.
- **Measurable quality.** A built-in evaluation suite scores your model with hidden tests, not the model's own confidence.

## Features

<table>
<tr>
<td width="50%" valign="top">

### 🤖 Multi-agent engineering workflow
Specialized agents carry a task from issue to merge request:
- repository analysis
- issue investigation
- architecture
- planning
- coding
- testing
- review
- GitLab delivery

Each runs as a step in a **LangGraph** workflow.

</td>
<td width="50%" valign="top">

### 🛡️ Approval gates & policies
- Supervised, assisted or autonomous execution modes.
- Mandatory approvals enforced by policy.
- Plans can be edited before you approve them.
- High-risk changes (dependencies, migrations, security code) are flagged for review.

</td>
</tr>
<tr>
<td valign="top">

### 📡 Live task details
- Step-by-step timeline, streamed live.
- Agent reasoning summaries.
- Diffs with a Monaco viewer.
- Sandbox test results.
- Review findings.
- Token and duration accounting for every agent.

</td>
<td valign="top">

### 🔁 Durable by design
- Workflow state is checkpointed in PostgreSQL after every step.
- A task can wait days for an approval.
- Tasks survive worker restarts.
- Retry and cancel resume from the last checkpoint.
- Stalled tasks are recovered automatically.

</td>
</tr>
<tr>
<td valign="top">

### 🧠 Code intelligence
- Incremental repository indexing with Tree-sitter symbols.
- Dependency graphs.
- Hybrid keyword and semantic search (Qdrant).

The agents work from real code context instead of guessing.

</td>
<td valign="top">

### ⚙️ Configuration-driven AI
These all live in the database and are edited in the admin UI:
- providers and models
- versioned prompts
- per-agent settings
- execution profiles
- workflow policies

Changes apply on the next agent step, with no rebuild or restart.

</td>
</tr>
<tr>
<td valign="top">

### 🔐 Enterprise security
- RBAC with custom roles and no privilege escalation.
- Session policies and sign-in lockout.
- Rate limiting and CSRF protection.
- Encrypted secrets with key rotation.
- Secret scanning before every commit.
- Searchable, exportable audit log.

</td>
<td valign="top">

### 📊 Operations ready
- Prometheus metrics and 13 alert rules.
- Alert delivery in-app, by e-mail, Slack, Teams or webhook.
- Provisioned Grafana dashboards: overview, agents & LLM, security.
- Backup, verify and restore scripts.
- Health checks, log rotation and an operations runbook.

</td>
</tr>
<tr>
<td valign="top">

### 🧪 Sandboxed execution
- Throw-away containers: no network, read-only root, non-root, no capabilities, resource limits.
- Project dependencies are installed in a separate step. That step can reach only allow-listed registries or your internal mirror, through a package proxy.
- Dependencies are cached per project.
- Tests always run offline.

</td>
<td valign="top">

### 🔌 Air-gap ready
- A single offline bundle holds every image, the installer and checksums.
- It never pulls from a registry (`pull_policy: never`).
- Preflight checks cover configuration, images and the host.
- Works with an internal GitLab, LLM and package mirror.
- No runtime internet dependency.

</td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
    A[GitLab issue<br/>or task description] --> B[Repository<br/>analysis]
    B --> C[Issue<br/>investigation]
    C --> D[Architecture &<br/>planning]
    D --> E{{Plan approval}}
    E -->|approved| F[Coding]
    E -->|changes requested| D
    F --> G[Tests in<br/>sandbox]
    G -->|failing| F
    G --> H[AI code<br/>review]
    H -->|changes required| F
    H --> I{{MR approval}}
    I --> J[Merge request<br/>in GitLab]
```

1. **Start a task:** from a GitLab issue or a free-form description. Pick the base branch and execution mode.
2. **Agents analyse:** they read the repository and the issue thread, then propose an implementation plan with risks and acceptance criteria.
3. **You approve the plan,** edit it, or request changes.
4. **Agents implement** on a new branch. Tests run in an isolated sandbox. Failing tests and review findings feed bounded fix loops.
5. **You approve the merge request,** and CodePilot opens it in GitLab with your identity and a full summary.

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/assets/screenshots/dashboard.png" alt="Dashboard"><p align="center"><b>Dashboard</b>: activity, agents and pending approvals</p></td>
<td width="50%"><img src="docs/assets/screenshots/task-details.png" alt="Task details"><p align="center"><b>Task details</b>: live workflow timeline</p></td>
</tr>
<tr>
<td><img src="docs/assets/screenshots/code-intelligence.png" alt="Code intelligence"><p align="center"><b>Code intelligence</b>: search, symbols and dependencies</p></td>
<td><img src="docs/assets/screenshots/admin-security-monitoring.png" alt="Security monitoring"><p align="center"><b>Security monitoring</b>: sign-ins, denials and key status</p></td>
</tr>
</table>

## Architecture

CodePilot is a **modular monolith**: one FastAPI codebase. A single backend image runs every application process; only the role differs.

```mermaid
flowchart TB
    U([Browser]) --> N[nginx<br/>UI + reverse proxy]
    N --> API[API<br/>FastAPI · SSE]
    API --> PG[(PostgreSQL<br/>state · checkpoints · audit)]
    API --> R[(Redis<br/>queues · events)]
    R --> W[Workflow worker<br/>LangGraph agents]
    R --> S[Sandbox worker]
    W --> PG
    W --> Q[(Qdrant<br/>code search)]
    W --> LLM[[Your LLM<br/>OpenAI-compatible]]
    W --> GL[[Your GitLab<br/>per-user OAuth]]
    S --> DP[Docker socket proxy] --> SB[Sandbox containers<br/>no network · read-only · non-root]
    SB -. dependency step only .-> PP[Package proxy<br/>allow-listed registries / mirror]
    B[Scheduler] --> R
```

| Process | Responsibility |
|---|---|
| `backend` | REST API, sessions, RBAC, live task events (SSE), Prometheus metrics |
| `worker` | LangGraph workflows, repository indexing, maintenance |
| `sandbox-worker` | The **only** process with Docker access, through a socket proxy limited to container endpoints |
| `package-proxy` | The only service a sandbox dependency step can reach; connects only to allow-listed package registries or mirrors |
| `scheduler` | Re-queues stalled tasks and refreshes repository indexes |

**Tech stack**

| Part | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy (async), Alembic, Celery, LangGraph, Tree-sitter |
| Data | PostgreSQL 16, Redis 7, Qdrant |
| Frontend | React 18, TypeScript, Vite, Tailwind, Radix UI, TanStack Query, Monaco. All bundled locally, no CDN. |
| Operations | Docker Compose, nginx, Prometheus, Alertmanager, Grafana |

## Quick start

**Run on a server.** You need an internet-connected Linux host with Docker.

```bash
git clone https://github.com/mkamranr/codepilot-enterprise.git && cd codepilot-enterprise
cp .env.example .env && chmod 600 .env
for k in ENCRYPTION_KEY SESSION_SECRET POSTGRES_PASSWORD GRAFANA_ADMIN_PASSWORD; do
  sed -i "s|^$k=.*|$k=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')|" .env
done                              # then set APP_URL and ADMIN_PASSWORD in .env
docker compose build && make sandbox-images
make preflight                    # checks .env, images and the host
docker compose up -d              # migrations run automatically
```

Next:
1. Open `APP_URL` and sign in as the administrator.
2. Connect GitLab (Admin Settings → Integrations).
3. Point the AI provider at your model.
4. If your projects' tests need packages, enable **Package sources** (Admin Settings → Configuration → Execution).

The full walkthrough, including the GitLab OAuth app, HTTPS and AI setup, is in **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

**Air-gapped network.** Run `make offline-bundle` on a connected machine, copy the file over, then run `sudo ./install.sh` on the target. See **[docs/OFFLINE_INSTALL.md](docs/OFFLINE_INSTALL.md)**.

**Develop locally.** No Docker is needed. You need Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node 20 or newer.

```powershell
.\scripts\dev.ps1 init     # dependencies + backend/.env with generated dev secrets
.\scripts\dev.ps1 up       # embedded Postgres, in-memory Redis, API :8000, worker, web :5173
.\scripts\dev.ps1 check    # lint, type checks, tests, API contract and air-gap checks
```

On Linux or macOS, use `make init` and `make check`.

## Quality

| Suite | What it covers | Run |
|---|---|---|
| Backend | OAuth/PKCE, RBAC and tenant isolation, the full issue → MR workflow with simulated worker restarts, sandbox hardening and dependency step, package proxy, security gates, alert delivery, metrics, backup round-trip, offline installer | `cd backend && uv run pytest` |
| Frontend | Components, live event handling, admin flows | `cd frontend && npm test` |
| End-to-end | Real backend and production UI in Chrome: sign-in, GitLab OAuth, a task from creation through plan and MR approval, audit trail | `make e2e` |
| AI evaluation | 10 reproducible scenarios scored with hidden tests (bug fix, REST endpoint, test generation, refactoring, SQL, React, auth vulnerability, failing test, multi-module feature, prompt-injection resistance) | `make eval LLM_URL=… MODEL=…` |

## Documentation

| Document | Contents |
|---|---|
| [Deployment guide](docs/DEPLOYMENT.md) | Server requirements, configuration, HTTPS, GitLab and AI setup, project dependencies, first task, troubleshooting |
| [Air-gapped installation](docs/OFFLINE_INSTALL.md) | Offline bundle, installer, internal mirrors, offline upgrades |
| [Operations runbook](docs/OPERATIONS.md) | Monitoring, alert delivery, sandbox dependencies, backups and restores, upgrades, scaling, recovery, key rotation, incidents |
| [AI evaluation](evaluation/README.md) | Scenarios, metrics and how to evaluate your model |
| [Implementation status](docs/IMPLEMENTATION_STATUS.md) | What is implemented and verified, and what comes next |
| [Changelog](CHANGELOG.md) | Release history |

## Project layout

```
backend/          FastAPI app, agents, LangGraph workflows, Celery workers, Alembic migrations, tests
frontend/         React + TypeScript UI, browser E2E suite (frontend/e2e)
infrastructure/   Dockerfiles (backend, web, sandbox images), nginx, Prometheus, Grafana, offline image list
evaluation/       AI evaluation harness and scenarios
scripts/          Development tools, operations (backup, restore, release), offline bundle and installer, E2E stack
docs/             Deployment, air-gapped installation, operations and status documentation
```

## Roadmap

**0.1.0**
- [x] Agents, workflow, approvals, sandbox execution and GitLab delivery
- [x] Repository intelligence (indexing, symbols, hybrid search)
- [x] Administration and security hardening
- [x] Production readiness: monitoring, backups, E2E and AI evaluation

**0.2.0**
- [x] Project dependencies in sandboxes (allow-listed package proxy, internal mirrors, per-project cache)
- [x] Alert delivery (in-app, e-mail, Slack, Teams, webhook)
- [x] Offline installation bundle for air-gapped networks

**Next**
- [ ] End-to-end tests in CI with real Docker (sandbox, package proxy, offline bundle)
- [ ] Per-project policy overrides in the admin UI
- [ ] Audit log retention
- [ ] Multi-host sandbox pool

## License

CodePilot Enterprise is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.

<div align="center">
<br>
<img src="docs/assets/logo.svg" alt="" width="28" height="28"><br>
<sub>CodePilot Enterprise · self-hosted AI engineering for GitLab</sub>
</div>
