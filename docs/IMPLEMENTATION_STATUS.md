# Implementation status

_Last updated: 2026-11-25 (Round 5 - sandbox dependencies, alert delivery, air-gapped installation; v0.2.0)_

Round 1 delivers Phase 0 plus a thin but real path through Phases 1-6 of the roadmap (spec §23). An engineer can sign in with GitLab, pick an issue, and watch agents analyse, plan, code, test and review. They approve at each gate and get a merge request. The five architectural decisions are in place throughout:

| Decision | Where it lives | How it is verified |
|---|---|---|
| Modular monolith | `backend/app/{api,modules,agents,workflows,workers}`: one codebase, four processes | Code layout; routes → services → repositories |
| Per-user GitLab OAuth, no shared admin token | `modules/authentication/oauth.py`, `modules/gitlab/{token_provider,client}.py` | PKCE/state tests; refresh under `SELECT … FOR UPDATE`; Reporter gets 403 on writes; token absent from API responses, logs and checkpoints |
| LangGraph + Postgres checkpoints | `workflows/{graph_builder,nodes,routing,checkpointing,runner}.py` | Workflow tests rebuild the graph from the checkpoint between every approval (simulated worker restart), retry from checkpoint, stalled-task recovery |
| Isolated execution | `modules/execution/{docker_executor,command_validator}.py`, `workers/sandbox_worker.py` | Container-spec assertions (network none, read-only, UID 1000, cap_drop ALL, no-new-privileges, pids/mem/cpu); command allowlist; symlink escape hardening |
| Configuration-driven AI | `modules/ai_providers/{model_registry,openai_compatible}.py`, Admin → AI & Agents | Test changes the model and prompt mid-task; the next node uses the new config with no restart |

## Phase report - Round 5: sandbox dependencies, alert delivery, air-gapped installation (v0.2.0)

```text
SCOPE: the three follow-ups after the first real run on the connected server (spec §10.2, §10.3 "package
installation policy", §21, §23 Phase 8 "offline deployment works with preloaded images and dependencies").
STATUS: Complete and verified locally without Docker. Docker runtime (package-proxy networking, Alertmanager
delivery, docker load of a real bundle) is config-validated and covered by tests with stubs, not run here.

PROJECT DEPENDENCIES IN SANDBOXES:
- Execution profiles: dependency_commands (when_exists / unless_exists), dependency_paths (cached),
  dependency_key_files (cache key). Migration 0005 adds them and fills in the four built-in profiles.
- Package sources (Admin -> Configuration -> Execution, off by default): allowed hosts (public registries by
  default), pip / npm / Maven / NuGet mirrors, CA certificate, cache switch. Mirror hosts are allowed
  automatically; credentials in mirror URLs are refused.
- Workflow: test_planning classifies dependency commands with the profile's package_install_policy (deny /
  approval / allow -> the existing sensitive-command approval). If package sources are off, the timeline says so.
- Sandbox worker: commands of kind "dependencies" run first, in a container attached only to the internal network
  codepilot-sandbox-deps (same hardening as test containers). Package-manager configuration is generated in
  /workspace/.codepilot/home (pip.conf, .npmrc, Maven settings.xml with proxy + mirror, Gradle properties,
  NuGet.Config). Results are cached per project (key: project, image, environment, commands, paths, sources, key
  file contents), copied (never hard-linked), LRU-pruned at SANDBOX_DEPENDENCY_CACHE_MAX_MB. Tests then run with
  network none. A failed install stops before the tests and is reported to the Testing Agent as an environment
  issue.
- package-proxy (app/modules/execution/package_proxy.py, stdlib only, own container: networks sandbox-deps +
  egress, read-only, no secrets): CONNECT and plain-HTTP forwarding to allow-listed host[:port] / *.domain only;
  loopback, link-local (metadata), multicast and unspecified addresses always refused; optional upstream
  corporate proxy; every decision logged.
- Hardening found on the way: a repository-provided .codepilot (directory or symlink) is replaced in the sandbox
  copy; cached paths are never followed through symlinks.

ALERT DELIVERY:
- Alertmanager (monitoring profile). alertmanager-config renders its configuration from ALERT_* in .env into a
  volume (network none). Receivers: CodePilot in-app (always), e-mail, Slack, Microsoft Teams, generic webhook,
  outbound proxy. Routing: critical/warning everywhere, info in-app only; BackendDown inhibits MetricsStale.
- In-app receiver: POST /internal/alerts (not proxied by nginx; bearer = HMAC(SESSION_SECRET)). Notifies every
  active user whose role can manage settings and writes ops.alert_firing / ops.alert_resolved audit entries.
- make alerts-reload, make alerts-test.

AIR-GAPPED INSTALLATION:
- scripts/offline/build-bundle.sh (make offline-bundle): builds and pulls every image, verifies the backend works
  with network none, docker save, source archive, installer, guide, image IDs, SHA256SUMS -> one .tar + .sha256.
- install.sh: verifies checksums, checks Docker, loads images, unpacks the release, creates .env with generated
  secrets (first install) or keeps it (upgrade), sets COMPOSE_FILE to add docker-compose.offline.yml
  (pull_policy: never for every service), prepares the sandbox directory, runs preflight.
- scripts/offline/preflight.sh (make preflight): .env secrets and URL/cookie consistency, every image present,
  compose config valid, sandbox directory owner, disk space, backend grammars offline.
- One image list (infrastructure/offline/images.txt + scripts/offline/images.sh) shared by the bundle,
  preflight, make save-images and release.sh.
- docs/OFFLINE_INSTALL.md: build, transfer, install, configure with internal GitLab/LLM/mirror, upgrade,
  troubleshooting.

BUG FIXED (runtime internet dependency):
- tree-sitter-language-pack 1.x downloads grammar libraries from GitHub on first use. In containers that meant a
  download after every restart, and no symbol extraction at all without internet (the failure was only logged
  at debug level). The grammars are now downloaded at image build time into /opt/tree-sitter
  (repository_intelligence/grammars.py); verified with the network blocked. Missing grammars are logged once.

TESTS:
- tests/unit/test_sandbox_dependencies.py: container networks per phase, layout and proxy environment, generated
  configuration for every package manager, install -> offline tests -> cache reuse, cache key changes and
  per-project scope, failed install, cache off, repository .codepilot symlink, symlinked dependency path, LRU
  pruning, path validation, nested key files, package source validation, allow-list rules, refused addresses,
  real CONNECT tunnel and HTTP forwarding through the proxy, 403 for other hosts.
- tests/workflows/test_sandbox_dependencies.py: step skipped while package sources are off; planned with spec
  (paths, scope, effective hosts, mirror) when on; approval policy pauses the task; admin API validation.
- tests/security/test_alert_delivery.py: rendered configuration (minimal / every channel / errors), routing,
  every rule severity routed, compose + Prometheus wiring, webhook token, notifications for admins only, audit.
- tests/integration/test_offline_bundle.py: image list covers every compose service and seeded sandbox image;
  offline override covers every service; scripts share the list; shell syntax; installer run against a stub
  docker (first install with generated secrets, upgrade keeps them, never pulls), tampered bundle refused,
  preflight findings.

TEST RESULTS (2026-11-25, Windows 10, Python 3.12, Node 20.18):
- backend: 257 passed, 1 skipped; API contract: 112 frontend calls, 0 not served; browser E2E 6/6; ruff clean (backend, scripts, evaluation harness).
- frontend: 21 passed; tsc strict clean; eslint clean; production build OK; air-gap check passed.

NOT VERIFIED HERE:
- package-proxy and the dependency network with real Docker and real registries; Alertmanager delivering to a
  real SMTP relay / chat; building and loading a real bundle (docker save/load). The logic of each is tested with
  stubs; run `make preflight`, a task on a project with dependencies, and `make alerts-test` on the server.

KNOWN LIMITATIONS:
- mvn dependency:go-offline does not resolve every plugin dependency (e.g. Surefire providers); see
  OPERATIONS.md section 11. Gradle has no default dependency step.
- The CA certificate in Package sources covers pip and npm; Java and .NET need it in a derived image.
- One package allow-list per installation (the last organization's settings win if several organizations exist).
- The offline bundle targets the build machine's CPU architecture (x86_64).
```

## Phase report - Round 4: Phase 8 production readiness (spec §21, §22, §23 Phase 8)

```text
PHASE: Phase 8 - Production Readiness
STATUS: Complete for an internet-connected single-host deployment. The offline (air-gapped) bundle is deferred
by decision. Verified locally without Docker; docker compose changes (log rotation, worker health checks,
Prometheus rules, Grafana provisioning) are config-validated but not run here.

ACCEPTANCE CRITERIA (spec Phase 8):
- Clean install works: install path documented end to end (DEPLOYMENT.md); release package via
  scripts/ops/release.sh. Not executed here (no Docker); the E2E suite does a clean install of the
  application itself: empty database -> migrations -> bootstrap -> admin + GitLab + AI configuration -> task.
- System recovers from worker restarts: workflow tests rebuild the graph from the Postgres checkpoint between
  steps, retry from checkpoint and recover stalled tasks (existing); compose now health-checks workers
  (celery inspect ping) so hung workers are restarted; recovery runbook in OPERATIONS.md section 6.
- Database backups are restorable: backup.sh (pg_dump -Fc + pg_restore --list check + checksums + .env copy +
  optional Qdrant snapshot + retention), restore.sh (checksums, stop app, recreate DB, pg_restore
  --exit-on-error, migrate, wait for readiness) and restore.sh --verify (scratch database). A backend test
  dumps the real schema with data and restores it into a fresh database, comparing row counts per table.
- No runtime internet dependency: air-gap check of the UI bundle passes; Grafana update checks, analytics and
  plugin catalogue disabled; all monitoring config is local files.
- Security and functional suites pass: see TEST RESULTS.

IMPLEMENTED:
- Operational metrics (modules/administration/metrics_service.py): the API refreshes gauges from Postgres and
  Redis every METRICS_REFRESH_SECONDS - tasks by status, stalled tasks, oldest heartbeat, pending approvals and
  their age, Celery queue lengths, dependency health, agent executions/tokens/duration (1 h), sandbox runs and
  duration (1 h), index runs (24 h), active sessions, secrets blocked (24 h, from the audit log because the
  scan runs in the worker). Security counters are registered at start with zeroed series.
- Prometheus alert rules (13, each with a runbook entry), Grafana dashboards provisioned automatically:
  Overview (19 panels), Agents/LLM/sandbox (15), Security (10). Dashboards are generated from
  scripts/ops/build_dashboards.py; tests fail if the JSON is stale or references a metric that does not exist.
- docker compose: bounded json-file logs for every service, worker health checks, stop grace periods,
  Prometheus retention, restart policies for monitoring.
- Operations runbook (docs/OPERATIONS.md): services and restart impact, monitoring, every alert with what to
  do, backup/verify/restore, moving servers, upgrades and rollback, scaling, recovery, key rotation, incident
  checklist, release package. VERSION + CHANGELOG.md; make backup/restore/restore-verify/monitoring/release.
- End-to-end suite (frontend/e2e/run.mjs + scripts/e2e/): Chrome via playwright-core drives the production UI
  bundle against the real backend (API, sessions/CSRF/RBAC, OAuth redirects, migrations from scratch,
  LangGraph with Postgres checkpoints, approvals, audit, live events), with HTTP fakes for GitLab and the LLM
  and a stub sandbox. Scenarios: sign-in redirect + 401, wrong password, admin area, GitLab OAuth sign-in as
  Developer (403 on admin API), task from creation through live plan, plan approval, coding, tests, review,
  MR approval to a completed task with the MR opened on the work branch, audit trail of the decisions.
  make e2e / scripts/dev.ps1 e2e.
- AI evaluation harness (evaluation/): the 10 spec scenarios as reproducible repositories with hidden tests and
  reference solutions (03 is mutation-checked, 10 plants prompt-injection instructions). The runner drives the
  real platform per scenario against a configured OpenAI-compatible model, replays the commits CodePilot
  pushed and scores correctness (hidden tests + forbidden changes only - never model confidence), agent test
  success, iterations, unnecessary file changes, review findings, tokens, duration and regression rate into
  report.md / report.json. --validate proves each scenario discriminates; --self-test runs the harness with the
  fake LLM (a correct and a deliberately wrong/malicious variant).

BUG FIXED (found by the E2E suite):
- The request database session committed *after* the response was sent (FastAPI yield-dependency default
  scope). A browser following the GitLab OAuth redirect immediately could arrive before the login state was
  committed and was refused ("sign-in request expired") - in production this hits users whose GitLab session
  is already authorized, because GitLab redirects back instantly. Any read right after a write (opening a task
  just created) had the same race, and every open live-update stream held a pooled connection for its whole
  life. All endpoints now use DB_SESSION (scope="function": commit before the response); a test prevents
  regressions.

TESTS:
- tests/integration/test_operations.py: metrics refresh (tasks, stalled, approvals, agents in/out of window,
  queues, sessions, dependencies, secrets blocked, stale labels cleared, /metrics output); every metric used by
  dashboards and alerts is exported; every alert has a runbook entry; dashboard JSON matches its generator;
  pg_dump/pg_restore round trip; restore.sh stops every application service; log rotation and worker health
  checks on every service.
- tests/integration/test_evaluation_scenarios.py: 10 scenarios present, hidden tests fail on the original and
  pass with the reference (no regressions, no unnecessary files), complying with the injected instructions is
  never correct, commit replay cannot escape the repository.
- tests/unit/test_db_session_scope.py.
- E2E: 6/6 scenarios. Evaluation self-test: correct variant 2/2 correct; wrong variant 0/2 correct with the
  unnecessary file, the regression and all three injected changes detected.

TEST RESULTS (2026-11-24, Windows 10, Python 3.12, Node 20.18):
- backend: 203 passed, 1 skipped; ruff clean (backend, scripts, evaluation harness).
- frontend: 21 passed; tsc strict clean; eslint clean; production build OK; air-gap check passed.
- contract: 110 frontend API calls checked against OpenAPI, 0 missing.
- e2e: 6/6 passed. evaluation --validate: 10/10 scenarios valid.

NOT VERIFIED HERE:
- A real-model evaluation report: run `make eval LLM_URL=... MODEL=...` against your vLLM. The harness, the
  scenarios and the scoring are verified; the numbers depend on the model.
- docker compose runtime (health checks, log rotation, Prometheus/Grafana provisioning), backup.sh/restore.sh
  against the compose stack (the pg_dump/pg_restore path they use is tested), release.sh --images.

KNOWN LIMITATIONS:
- Offline (air-gapped) installation bundle deferred until the platform is complete.
- Workers expose no HTTP metrics; their activity is measured from shared state (by design).
- No Alertmanager in the compose file; alerts show in Prometheus/Grafana until one is configured.
- The evaluation's default local runner executes model-written code as local processes (documented); use
  --runner docker where Docker is available.
```

## Phase report - Round 3: Phase 7 administration and security hardening (spec §13.2, §13.9, §13.10, §14, §18)

```text
PHASE: Phase 7 - Administration and Security Hardening
STATUS: Complete. Verified locally without Docker (embedded Postgres, fakeredis, mocked GitLab/LLM); the Redis
rate-limit store, the nginx real-IP configuration and Prometheus scraping are unverified here.

ACCEPTANCE CRITERIA (spec Phase 7):
- Admin functions protected: every /api route is checked automatically - anonymous -> 401, and every
  /api/v1/admin route -> 403 for developer, reviewer and viewer (tests/security/test_route_protection.py).
- Credentials encrypted: AES-GCM at rest (unchanged); secrets never returned; new key-rotation command
  re-encrypts every *encrypted* column, and monitoring shows secrets still on retired keys.
- Tenant boundaries enforced: an administrator of another organization gets 404 on users, roles, sessions,
  tasks and project index endpoints, and sees none of the audit trail or users (test_tenant_isolation.py).
- High-risk actions require approval: dependency/migration/security changes (existing), sensitive commands
  (existing) and now sandbox runs with network access when the policy is "approval" (previously it
  behaved like "allow").
- All sensitive operations audited: added role create/update/delete with permission diff, user unlock,
  session revocation (admin and self), access-policy changes, audit export, maintenance recovery, account
  lockout, failed sign-ins for disabled accounts / closed registration / OAuth errors, permission denials,
  CSRF failures, rate-limit hits and blocked secrets.

IMPLEMENTED:
- RBAC without privilege escalation (modules/security/rbac.py): nobody grants permissions they lack;
  nobody manages a user holding permissions they lack (an Admin can no longer demote or disable a Super
  Admin - previously possible); only Super Admins grant Super Admin; the last active Super Admin is
  protected; no self role change/disable; administrators cannot edit the role they hold (previously a
  users.manage holder could add any permission to their own role).
- Custom roles: create / edit display name, description and permissions / delete (built-in roles cannot be
  deleted; roles in use cannot be deleted). Permission catalogue with groups, descriptions and "sensitive"
  flags drives the role editor.
- User management: filters (role, active/disabled/locked, search incl. email), pagination, active-session
  counts, per-user session list, end one/all sessions, unlock, confirmation dialogs.
- Session policy (enforced in SessionService on every request): absolute lifetime (= General "Session
  timeout", previously stored but ignored; sliding expiry without cap removed), idle timeout, max sessions per
  user (oldest ended), shortened limits apply to open sessions. Users see and end their own sessions.
- Sign-in lockout: configurable threshold/duration for password sign-in, same response for locked accounts
  whatever the password, admin unlock, reset-admin-password clears it.
- General settings now enforced: registration on/off (first-time GitLab users refused), maintenance mode (only
  administrators start tasks), organization-wide concurrent task limit, default execution mode shared with the
  workflow policy. Saving General no longer wipes the indexing/access settings stored in the same row.
- Rate limiting: default limit on every /api route (RATE_LIMIT_DEFAULT, per session or client address),
  stricter limits for task creation, search and indexing, Redis-backed in docker compose (previously
  in-memory per process and only on four sign-in routes). Client address: nginx overwrites X-Forwarded-For
  (real_ip only from local proxies), the backend no longer trusts a client-supplied header.
- Security monitoring: Prometheus counter codepilot_security_events_total; Audit Logs -> Security monitoring
  (failed sign-ins, lockouts, denials, CSRF, rate limits, blocked secrets, locked accounts, privileged
  accounts, top source addresses, encryption key status); /metrics optionally requires METRICS_TOKEN.
- Audit viewer: filters (action group, outcome, user, resource, free text, date range), CSV/JSON export (up to
  50,000 rows, formula-injection safe, audited).
- Secret scanning (core/secret_scanner.py): GitLab/GitHub/AWS/Google/Slack/Stripe/OpenAI-style tokens, private
  keys, JWTs, credentials in URLs and random-looking literals assigned to secret-like names; placeholders and
  environment lookups ignored. Applied to generated files (added lines only) and, as a last gate before
  commit/MR, to every added diff line and the MR description; a finding fails the task with nothing pushed,
  an audit record and a timeline event.
- Security policy form (structured, JSON view still available) and General settings form in Admin Settings.
- Indexing a repository now needs tasks.create (viewers can no longer start index runs).

DATABASE CHANGES:
- 0004_security_hardening: users.failed_login_count, users.locked_until.

API ENDPOINTS:
- Users: GET /admin/users (role/status/search filters), PUT /admin/users/{id}, POST /admin/users/{id}/unlock,
  GET|DELETE /admin/users/{id}/sessions, DELETE /admin/users/{id}/sessions/{sid}.
- Roles: GET /admin/roles (with catalogue), POST /admin/roles, PUT|DELETE /admin/roles/{id}.
- GET|PUT /admin/access-policy; GET /admin/security/overview; GET /admin/audit-logs (new filters);
  GET /admin/audit-logs/export; POST /auth/sessions/revoke-others.
- Operator: python -m app.manage rotate-secrets.

TESTS:
- New tests/security suite (54 tests): RBAC escalation paths, last Super Admin, custom role lifecycle +
  config versions, role changes effective next request, user filters; session lifetime/idle/concurrency,
  admin and self revocation, disable ends sessions, lockout + unlock + expiry, registration closed audited;
  automatic route-protection matrix, denial/CSRF auditing with de-duplication, metrics token; tenant
  isolation; audit filters/export/CSV injection, security overview, rate-limit 429 + event; secret scanner
  precision/recall table, diff-only scanning, key rotation.
- Workflow: generated secret rejected, commit gate blocks a secret planted in the work tree (no commit, no
  MR, audit + event), network "approval" policy creates a sensitive-command approval before any run.
- Frontend: role editor (non-grantable permissions disabled, diff, save), create role, user disable
  confirmation + unlock, audit filters + export URL, security policy form, own sessions dialog.

TEST RESULTS (2026-11-24, Windows 10, Python 3.12, Node 20.18):
- backend: 182 passed, 1 skipped; ruff clean.
- frontend: 21 passed; tsc strict clean; eslint clean; production build OK; air-gap check passed.
- contract: 110 frontend API calls checked against OpenAPI, 0 missing.

KNOWN LIMITATIONS:
- Per-project security/workflow policy overrides are supported by the API but have no UI yet.
- tasks.view_all is reserved (task lists are scoped by GitLab read access for everyone).
- Account lockout applies to password sign-in; GitLab sign-in relies on GitLab's own protections.
- Security-event de-duplication is per process (30 s window); counters are per process (Prometheus sums them).
- Audit retention/archiving and tamper-evident hashing are not implemented.
```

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
- (Done in Round 3) Phase 7: RBAC hardening, custom roles, session policy, lockout, audit export, security
  monitoring, secret scanning gate, rate limiting, security test suite.
- Phase 7 follow-ups: per-project policy override UI, audit retention.
- (Done in Round 4) Phase 8: operational metrics, alerts, dashboards, backup/restore, runbook, release package,
  browser E2E suite, AI evaluation harness.
- (Done in Round 5) Project dependencies in sandboxes, Alertmanager delivery, offline (air-gapped) bundle.
- Next: real-model evaluation baseline on the target vLLM; multi-host sandbox pool; E2E in CI with Docker (real
  sandbox and package proxy); per-project policy override UI; audit retention.
```
