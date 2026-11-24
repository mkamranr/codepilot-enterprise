# Implementation status

_Last updated: 2026-11-24 (Round 2 - Phase 4 repository intelligence)_

Round 1 delivers Phase 0 plus a thin but real path through Phases 1-6 of the roadmap (spec §23). An engineer can sign in with GitLab, pick an issue, and watch agents analyse, plan, code, test and review. They approve at each gate and get a merge request. The five architectural decisions are in place throughout:

| Decision | Where it lives | How it is verified |
|---|---|---|
| Modular monolith | `backend/app/{api,modules,agents,workflows,workers}`: one codebase, four processes | Code layout; routes → services → repositories |
| Per-user GitLab OAuth, no shared admin token | `modules/authentication/oauth.py`, `modules/gitlab/{token_provider,client}.py` | PKCE/state tests; refresh under `SELECT … FOR UPDATE`; Reporter gets 403 on writes; token absent from API responses, logs and checkpoints |
| LangGraph + Postgres checkpoints | `workflows/{graph_builder,nodes,routing,checkpointing,runner}.py` | Workflow tests rebuild the graph from the checkpoint between every approval (simulated worker restart), retry from checkpoint, stalled-task recovery |
| Isolated execution | `modules/execution/{docker_executor,command_validator}.py`, `workers/sandbox_worker.py` | Container-spec assertions (network none, read-only, UID 1000, cap_drop ALL, no-new-privileges, pids/mem/cpu); command allowlist; symlink escape hardening |
| Configuration-driven AI | `modules/ai_providers/{model_registry,openai_compatible}.py`, Admin → AI & Agents | Test changes the model and prompt mid-task; the next node uses the new config with no restart |

## Phase report - Round 2: Phase 4 repository intelligence (spec §9, §16.5, §28.6)

```text
PHASE: Phase 4 - Repository Intelligence (depth)
STATUS: Complete. Verified locally without Docker (embedded Postgres, embedded Qdrant, mocked GitLab and
embedding endpoint); real Qdrant server, real GitLab and a real embedding model are unverified here.

IMPLEMENTED:
- Persistent index per (project, branch): files (language, role, hash, imports, facts), Tree-sitter symbols,
  syntax-aware chunks (function/class/method boundaries, large classes split per method, overlapping windows for
  text files, size caps) with Postgres full-text search, and resolved import dependencies (python, js/ts incl.
  @/ aliases, java, go; others recorded as external).
- Incremental indexing: content hashes per file; unchanged files are skipped, changed/added files are re-parsed,
  re-chunked and re-embedded, removed files are dropped from Postgres and Qdrant. Same commit + same embedding
  model = "up to date" in one GitLab call. Full rebuild on demand or when the embedding model changes.
- Exclusions: .gitignore, .dockerignore, default dependency/build folders, binaries, security-policy sensitive
  files and size limits, plus admin-configured patterns.
- Qdrant semantic index: one collection per embedding dimension, spec §9.3 payload (project_id, repository_id,
  branch, file_path, language, symbol_name, chunk_type, commit_sha, content_hash, visibility, organization_id),
  every query filtered by organization + project + branch. Embeddings via the OpenAI-compatible /v1/embeddings
  endpoint of an admin-assigned model profile (configuration-driven; no model names in code).
- Hybrid retrieval: Reciprocal Rank Fusion of keyword (ts_rank_cd) and semantic results with a symbol boost;
  plus exact substring, symbol lookup, file lookup and dependency lookup (imports / imported-by / external).
  Without an embedding model, hybrid = keyword + symbol and the UI says why semantic search is off.
- Agents: issue investigation, architecture and planning receive index candidates (hybrid hits + import
  neighbours). Content always comes from the task workspace; candidates missing there are dropped and changed
  ones are flagged (retrieved context verified against the active commit).
- Repository summary from the index: languages and lines, file roles, frameworks (from manifests), API endpoints
  (FastAPI/Flask/Express/Spring/ASP.NET patterns), data models, tests, dependency counts.
- Per-user OAuth preserved: an index run downloads with the requesting user's token; automatic refreshes run as
  the user who last indexed the branch; every read endpoint re-checks the caller's GitLab access.
- Worker queue "indexing" (workflow worker container), beat job maintenance.refresh_indexes (auto-refresh
  interval set by admins; failed automatic runs are not retried in a loop), stale-run detection.
- Admin Settings → Configuration → Repository Indexing: enable, embedding model, batch size, chunk size/overlap,
  max files, extra exclusions, auto-refresh interval (versioned + audited like other config).
- UI: Project → Code Intelligence tab (index status with live progress, branch picker, update/full rebuild,
  search with six modes and line-numbered snippets, dependency panel, repository summary, index history).

DATABASE CHANGES:
- 0002_local_accounts: users.password_hash (local administrator sign-in).
- 0003_repository_index: repository_files, repository_symbols, repository_chunks (generated tsvector + GIN),
  repository_dependencies; repository_indexes gains mode, trigger, triggered_by_id, previous_commit_sha,
  chunk_count, embedding_model, stats.

API ENDPOINTS:
- POST /projects/{id}/index, GET /projects/{id}/index/status, GET /projects/{id}/index/history,
  POST /projects/{id}/search (hybrid|semantic|keyword|exact|symbol|file), GET /projects/{id}/symbols,
  GET /projects/{id}/dependencies, GET /projects/{id}/repository-summary (index summary + agent analysis).
- GET/PUT /admin/indexing.
- Auth (Round 1.5): POST /auth/local/login, POST /auth/password, GET /auth/options.

TESTS:
- Unit: chunk boundaries / method splitting / windows / caps, identifier splitting, endpoint + model facts and
  roles, dependency resolution for python/ts/java/go, embeddings client.
- Integration (real Postgres, embedded Qdrant, respx GitLab + embeddings): full index with exclusions, payload
  metadata and all search modes; incremental update (changed/added/removed counts, only changed chunks embedded,
  stale vectors deleted, up-to-date short-circuit, full rebuild); no embedding model and embedding outage
  (index completes, keyword search works); concurrent-run 409, failed branch, stale run recovery; admin
  settings validation; exclude patterns and disabled indexing; agent context verification against a newer
  workspace; auto-refresh scheduling as the last user.
- Frontend: Code Intelligence tab (index request, search modes, semantic disabled state).

TEST RESULTS (2026-11-24, Windows 10, Python 3.12, Node 20.18):
- backend: 125 passed, 1 skipped; ruff clean.
- frontend: 15 passed; tsc strict clean; eslint clean; production build OK; air-gap check passed.
- contract: 92 frontend API calls checked against OpenAPI, 0 missing.

KNOWN LIMITATIONS:
- Each incremental run downloads the branch archive and hashes files (only changed files are processed);
  using GitLab's compare API to fetch only changed files is a later optimisation for very large repositories.
- Dependency resolution is heuristic (no build-tool module resolution; C# usings are recorded as external).
- commit_sha in a vector payload is the commit at which that chunk was last (re)embedded; content_hash is the
  authoritative freshness check.
- Unverified here: Qdrant server, real embedding model quality, very large repositories.
```

## Phase report - Round 1 (spec §28.6)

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
- Validate on the connected test server: docker compose up, GitLab OAuth, llm_smoke.py, index a real project
  with an embedding model, one supervised task end to end; fold any API shape differences back into fixtures.
- (Done in Round 2) Phase 4 depth: semantic indexing, incremental runs, index history, symbols endpoint.
- Phase 7: admin hardening (role editor UX, session policies, audit export), security test suite.
- Phase 8: analytics, backup/restore runbook, Playwright E2E, AI evaluation harness, multi-host sandbox pool.
```
