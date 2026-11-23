# CodePilot Enterprise

A self-hosted AI engineering platform for GitLab. Engineers pick an issue (or describe a task). CodePilot then analyses the repository, investigates the issue and proposes a plan. After a human approves the plan, it writes the code and runs the tests in an isolated sandbox. It also reviews its own changes and opens a merge request. Every step is visible live, and every decision is governed by approvals and audited.

Built to run fully on-premises and **air-gapped**:
- The LLM is your own OpenAI-compatible endpoint (vLLM).
- GitLab is your self-managed instance.
- The UI loads nothing from the internet.

## Architecture in one paragraph

CodePilot is one **modular monolith** (`backend/app`, FastAPI) deployed as four processes from one image:

| Process | Role |
|---|---|
| API | HTTP and live updates |
| `worker` | Runs LangGraph workflows |
| `scheduler` | Celery beat; recovers stalled tasks |
| `sandbox-worker` | The only process with Docker access, via a restricted socket proxy |

How the main pieces work:
- **Identity.** Each user signs in with **GitLab OAuth**. All GitLab calls use that user's own token, so GitLab permissions are always respected and there is no shared admin token. Tokens are encrypted at rest and never reach the browser or the workflow state.
- **Workflows.** These are **LangGraph graphs with Postgres checkpoints**. A task can wait days for an approval, and it survives worker restarts. Cancel and retry resume from the last checkpoint.
- **Sandboxes.** Generated code and repository tests run only in **sandbox containers**: network `none`, read-only root, non-root user, all capabilities dropped, with CPU, memory, PID and time limits.
- **Runtime configuration.** The vLLM endpoint, models, prompts (versioned), agent settings, execution profiles and policies all live in the database. They are edited in **Administration** and take effect on the next agent step, with no rebuild or restart.

## Repository layout

```
backend/          FastAPI app, agents, LangGraph workflows, Celery workers, Alembic migrations, tests
frontend/         React + TypeScript (Vite, Tailwind, Radix, TanStack Query, Monaco - all bundled locally)
infrastructure/   Dockerfiles (backend, web, sandbox images), nginx, Prometheus/Grafana
scripts/          dev.ps1 (Windows dev), development/ (GitLab fixture recorder, LLM smoke test, contract check)
docs/             IMPLEMENTATION_STATUS.md
```

## Local development (no Docker needed)

Requirements: Python 3.12 via [uv](https://docs.astral.sh/uv/), and Node 20 or newer.

```powershell
.\scripts\dev.ps1 init     # uv sync, npm install, backend/.env with generated dev secrets
.\scripts\dev.ps1 up       # embedded Postgres + in-memory Redis, migrations, API :8000, worker, web :5173
.\scripts\dev.ps1 check    # everything CI should run
```

Linux/macOS: `make init`, `make check`. Run the individual commands as listed in `scripts/dev.ps1`.

Notes:
- `dev_services.py` gives you real PostgreSQL (via `pgserver`) and an in-memory Redis (`fakeredis`). It is for development only.
- Sign-in needs a reachable GitLab. Set `GITLAB_BOOTSTRAP_*` in `backend/.env`.
- Tests never need GitLab or an LLM. They replay recorded HTTP fixtures (see `backend/tests/fixtures/gitlab/README.md`).
- Sandbox execution needs Docker. Without it, a task fails at the testing stage with a clear error.

## Tests

```
cd backend  && uv run pytest -q        # real Postgres (embedded), fakeredis, respx fixtures for GitLab + vLLM
cd frontend && npm test                # Vitest + Testing Library
```

The backend suite covers:
- OAuth with PKCE and state, and token refresh under a row lock.
- Per-user authorization.
- The full issue → MR workflow, including simulated worker restarts mid-approval.
- Live config changes mid-task.
- Bounded fix loops, cancellation and stalled-task recovery.
- Sandbox container hardening, path confinement and secret redaction.

## Deployment (single host, Docker Compose)

1. **On a connected build machine:**
   ```
   make images save-images
   ```
   This builds the backend, web and sandbox images, pulls the third-party images and writes one `.tar`. Carry the tar and the repository into the network.
2. **On the target host:**
   ```
   docker load -i codepilot-images-<version>.tar
   cp .env.example .env
   ```
   Fill in the secrets and `GITLAB_BOOTSTRAP_*`. Then create `EXECUTION_DATA_HOST_DIR` owned by UID 1000.
3. **Start it:** `docker compose up -d`. Monitoring is optional: `docker compose --profile monitoring up -d`.
4. **Create the GitLab OAuth application** with:
   - redirect URI `${APP_URL}/api/v1/auth/gitlab/callback`
   - type confidential
   - scopes `api read_user`
5. **Sign in.** The first user, or anyone in `BOOTSTRAP_ADMIN_USERNAMES`, becomes Super Admin.
6. **Connect the model.** Open Administration → AI & Agents and add your vLLM endpoint. Use *Test connection*, then assign models to agents.
7. **Check the model** from inside the network: `uv run python ../scripts/development/llm_smoke.py --base-url http://<vllm>/v1`. It reports whether the model supports structured output.

Requirements and behaviour:
- The production stack refuses to start without strong `SESSION_SECRET` and `ENCRYPTION_KEY` values and `COOKIE_SECURE=true`.
- Serve it behind TLS by terminating at your load balancer or adding certificates to nginx.
- Sandbox images are never pulled automatically. A missing image fails the test stage with a clear error.
- Because sandboxes have no network, project dependencies must come from a derived image or an internal mirror. See the comments in `infrastructure/docker/sandbox/*/Dockerfile`.

## Status

Step-by-step server setup: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

See [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) for what is implemented, what was verified where, and what comes next.
