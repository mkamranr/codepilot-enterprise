# Implementation status

_Last updated: 2026-11-23 (Round 1 - vertical slice)_

Round 1 delivers Phase 0 plus a thin but real path through Phases 1-6 of the roadmap (spec §23). An engineer can sign in with GitLab, pick an issue, and watch agents analyse, plan, code, test and review. They approve at each gate and get a merge request. The five architectural decisions are in place throughout:

| Decision | Where it lives | How it is verified |
|---|---|---|
| Modular monolith | `backend/app/{api,modules,agents,workflows,workers}`: one codebase, four processes | Code layout; routes → services → repositories |
| Per-user GitLab OAuth, no shared admin token | `modules/authentication/oauth.py`, `modules/gitlab/{token_provider,client}.py` | PKCE/state tests; refresh under `SELECT … FOR UPDATE`; Reporter gets 403 on writes; token absent from API responses, logs and checkpoints |
| LangGraph + Postgres checkpoints | `workflows/{graph_builder,nodes,routing,checkpointing,runner}.py` | Workflow tests rebuild the graph from the checkpoint between every approval (simulated worker restart), retry from checkpoint, stalled-task recovery |
| Isolated execution | `modules/execution/{docker_executor,command_validator}.py`, `workers/sandbox_worker.py` | Container-spec assertions (network none, read-only, UID 1000, cap_drop ALL, no-new-privileges, pids/mem/cpu); command allowlist; symlink escape hardening |
| Configuration-driven AI | `modules/ai_providers/{model_registry,openai_compatible}.py`, Admin → AI & Agents | Test changes the model and prompt mid-task; the next node uses the new config with no restart |

## Phase report (spec §28.6)

```text
PHASE: Round 1 - vertical slice (Phase 0 + thin Phases 1-6)
STATUS: Complete for the slice. Verified locally without Docker; Docker, real GitLab and real vLLM paths are unverified here (see below).

IMPLEMENTED:
- Foundation: FastAPI app factory, pydantic-settings (production refuses weak secrets or insecure cookies), JSON
  logging with secret redaction, error hierarchy, request ids, CSRF double-submit, security headers, rate limiting
  on auth, health (/health, /health/ready, /health/live), Prometheus /metrics (internal only).
- Auth: GitLab OAuth Authorization Code + PKCE (S256) + server-side state; opaque hashed session cookie;
  AES-GCM token encryption with key rotation; token refresh under row lock; sessions list/revoke; RBAC roles and
  permissions; bootstrap admin.
- GitLab: async REST v4 client (pagination, retries on idempotent GETs, custom CA/TLS); projects, branches,
  commits, tree, files, issues and notes, MRs; write-access verification and protected-branch refusal before
  every write; idempotent check-before-create for branch, commit and MR.
- Tasks: lifecycle state machine, per-task monotonic events with Redis fan-out, SSE with Last-Event-ID replay,
  approvals (plan, code modification, sensitive command, MR, intervention) with approve/reject/request-changes and
  edited plans, policy engine (global/project/mode; mandatory approvals locked), cancel/retry, dashboard,
  activity, notifications.
- AI configuration: providers (encrypted keys, test connection, list models), model profiles, agent configs,
  versioned prompts with activation, execution profiles, workflow and security policies, config version history.
  Defaults are seeded from backend/app/seeds/defaults.yaml; there are no hard-coded model names.
- Agents: repository analyzer, issue investigator, architecture, planning, coding (structured edits through a
  path-confined file tool), testing (command selection + failure analysis), review (severity, confirmed vs
  potential), GitLab agent (service calls only). Untrusted content is wrapped as data; tool allowlists per agent.
- Workflow: LangGraph graph with interrupts at approval gates, deterministic routing, bounded coding/fix/review
  loops escalating to an intervention approval, token/iteration/duration budgets, advisory lock per task,
  heartbeat, recovery job.
- Workers: Celery queues workflows / sandbox / maintenance (acks_late, reject_on_worker_lost, prefetch 1);
  beat schedules stalled-task recovery.
- Sandbox: Docker executor via socket proxy; per-run workspace copy; no image pulls; output caps and redaction;
  JUnit collection.
- Repository context: gitignore-aware scanner with sensitive-file exclusions, tree-sitter symbols, keyword +
  symbol + path-hint context builder within the model's token budget.
- Frontend: app shell (sidebar, org switcher, Ctrl+K, notifications), login, dashboard, projects, project
  workspace, 5-step create-task wizard, tasks list, Task Details, approval center, activity, admin
  (AI & Agents, Platform, Users & audit). Task Details includes the live timeline, execution panel, approval
  banner, and tabs: Overview, Plan (editable), Changes (Monaco diff), Tests, Review, Agents, Logs (virtualized).
- Infrastructure: docker-compose (nginx/web, backend, worker, scheduler, sandbox-worker, docker-socket-proxy,
  migrate, postgres, redis, qdrant, optional prometheus/grafana), backend/web/sandbox Dockerfiles, nginx with
  SSE passthrough and CSP, .env.example, Makefile, scripts/dev.ps1.
- Dev tooling: dev_services.py (embedded Postgres + in-memory Redis), record_gitlab_fixtures.py (read-only,
  redacting, shape comparison), llm_smoke.py, check_api_paths.py (frontend ↔ OpenAPI contract), npm run
  check:airgap.

DATABASE CHANGES:
- Alembic 0001_initial: 31 tables - organizations, users, roles, user_sessions, oauth_states, gitlab_instances,
  gitlab_accounts, projects, project_access, user_project_preferences, ai_providers, model_profiles,
  agent_configurations, prompt_versions, execution_profiles, policies, system_settings, config_versions,
  engineering_tasks, task_events, task_approvals, task_artifacts, agent_executions, code_changes, test_runs,
  code_reviews, review_findings, merge_requests, repository_indexes, notifications, audit_logs.
- LangGraph checkpoint tables are created by AsyncPostgresSaver.setup() on first worker start.

API ENDPOINTS:
- /api/v1/auth: gitlab/login, gitlab/callback, instances, me, me/preferences, logout, sessions.
- /api/v1/gitlab: instances, projects (+recent, detail, branches, commits, issues, issue, tree, files,
  merge-requests, preferences).
- /api/v1/tasks: CRUD, start, cancel, retry, events, events/stream (SSE), logs, plan, changes, tests, review,
  agents, artifacts, merge-request.
- /api/v1/approvals: list, detail, approve, reject, request-changes.
- /api/v1/dashboard/summary, /activity, /notifications, /policies/effective.
- /api/v1/projects/{id}: index, index/status, search, repository-summary (semantic index reports "not available").
- /api/v1/admin: gitlab, ai/providers, ai/models, agents + prompts, execution-profiles, workflow-policies,
  security-policies, settings, users, roles, audit-logs, config-versions, system-health,
  maintenance/recover-stalled.

UI SCREENS:
- Login (local administrator + GitLab OAuth; GitLab sign-in configured and enabled/disabled in Admin Settings), Dashboard (period selector, engineering-impact chart, agent status), Projects (workspace with status
  tabs + "Create New Project" stepper), Project workspace, Agents + Agent detail, Create task wizard (stepper),
  Tasks, Task Details, Approval center, Activity, Reports, Admin Settings: Configuration / Integrations /
  Users & Access / Audit Logs. Visual target: frontend/design.png (preview with frontend/scripts/ui-preview.mjs).
- New aggregate APIs: /dashboard/summary?period=7d|30d|90d, /agents, /agents/{name}, /gitlab/projects/workspace.

TESTS:
- Backend (pytest, real embedded Postgres, fakeredis, respx fixtures for GitLab and vLLM): auth/OAuth, tasks and
  approvals, admin AI config, frontend response-shape contract, unit tests (execution sandbox, workspace and
  secrets, LLM client, GitLab agent), and 7 end-to-end workflow tests: happy path with restarts, retry from
  checkpoint, bounded fix loop → intervention, plan request-changes, cancellation, LLM failure, stalled recovery.
- Frontend (Vitest + Testing Library): event merge and invalidation, Task Details (timeline, execution
  panel, live SSE append without duplicates, plan approve and edited-plan approve, permission-hidden actions,
  failure + retry), role-gated navigation, wizard validation with policy-locked approvals. Unmocked requests
  fail the test.

TEST RESULTS (2026-11-23, Windows 10, Python 3.12, Node 20.18):
- backend: 94 passed, 1 skipped (symlink-escape test needs symlink privileges on Windows; runs on Linux CI);
  ruff clean.
- frontend: 11 passed; tsc strict clean; eslint clean; production build OK; air-gap check passed (no CDN
  references in dist/).
- contract: 68 frontend API calls checked against OpenAPI, 0 missing.
- manual smoke: API on embedded Postgres + in-memory Redis - readiness OK, migrations applied, /metrics
  exported; Celery worker started on Windows (solo pool) and executed maintenance.recover_stalled.

KNOWN LIMITATIONS:
- Unverified here (no Docker, no GitLab, no vLLM reachable from the dev machine):
  - docker compose up end-to-end and image builds;
  - real sandbox container runs (container spec is asserted with a mocked Docker SDK);
  - real GitLab OAuth and write APIs (fixtures follow the v4 docs; run record_gitlab_fixtures.py inside the
    network to compare shapes);
  - real model behaviour (run llm_smoke.py).
- Semantic (Qdrant) indexing is wired in compose, but retrieval is keyword/symbol based; the index endpoints
  report "not available".
- Reports covers task/agent/token metrics from the database; the AI evaluation suite (spec §22.3) is not implemented.
- Single organization per deployment in the UI (the data model is multi-tenant and queries are org-scoped).
- Sandbox images contain toolchains only; project dependencies must come from derived images or an internal
  mirror because sandboxes have no network.
- Frontend tests mock fetch/EventSource; there is no browser E2E suite yet (Playwright planned).

NEXT PHASE:
- Validate in the air-gapped environment: record_gitlab_fixtures.py, llm_smoke.py, docker compose up, one
  supervised task end to end on a test project; fold any API shape differences back into fixtures.
- Phase 4 depth: Qdrant semantic indexing (incremental, per-commit), index history, symbols endpoint.
- Phase 7: admin hardening (role editor UX, session policies, audit export), security test suite.
- Phase 8: analytics, backup/restore runbook, Playwright E2E, AI evaluation harness, multi-host sandbox pool.
```
