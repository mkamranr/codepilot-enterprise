# Changelog

Versions follow [Semantic Versioning](https://semver.org). The version lives in `VERSION`; image tags use it
(`CODEPILOT_VERSION`). Upgrade steps are in `docs/OPERATIONS.md` ("Upgrades").

## [0.2.0] - 2026-11-25

### Added
- **Project dependencies in sandboxes.** Execution profiles have a dependency step (`dependency_commands`,
  `dependency_paths`, `dependency_key_files`) that runs before the tests. Its container's only network is the internal
  `codepilot-sandbox-deps` network, where the new `package-proxy` service allows connections only to the
  configured registries or mirrors. Installed dependencies are cached per project, keyed on the manifests and lock
  files; the tests still run with no network. Built-in profiles install from `requirements*.txt`, `package-lock.json`
  / `package.json` (`--ignore-scripts`), `*.csproj` / `*.sln` and `pom.xml`. Configure it under Admin Settings →
  Configuration → Execution → **Package sources** (off by default): allowed hosts, pip / npm / Maven / NuGet
  mirrors, CA certificate and cache. Each profile's `package_install_policy` (deny, approval, allow) applies.
- **Alert delivery.** Alertmanager is part of the monitoring profile. Alerts always reach administrators as
  CodePilot notifications and are audited (`ops.alert_firing`, `ops.alert_resolved`). They are also delivered
  by e-mail, Slack, Microsoft Teams or a generic webhook once `ALERT_*` is set in `.env`. `make alerts-reload`
  applies changes and `make alerts-test` sends a test alert.
- **Air-gapped installation.** `make offline-bundle` builds one file containing every image, the source, an
  installer and checksums. `install.sh` checks the bundle, loads the images, creates `.env` with generated secrets
  and sets `docker-compose.offline.yml` (`pull_policy: never`); it also upgrades existing installations and keeps
  `.env`. `make preflight` checks `.env`, the images, the compose configuration, the sandbox directory and disk
  space. Guide: `docs/OFFLINE_INSTALL.md`.

### Fixed
- The tree-sitter grammars used for symbol extraction were downloaded from GitHub at runtime, on first use in
  every new container. They are now downloaded when the backend image is built, so code intelligence works
  without internet access and after restarts. Missing grammars are logged once instead of silently skipped.
- A `.codepilot` directory or symlink shipped in a repository is replaced by a fresh one in the sandbox copy.

### Upgrade notes
- Rebuild the images (`docker compose build && make sandbox-images`) and run `docker compose up -d`. This creates
  `package-proxy` and the `codepilot-sandbox-deps` network. Run `make monitoring` again to add Alertmanager.
- Migration `0005` adds the dependency fields and fills them in for the four built-in profiles (only where no
  dependency step was configured). It changes their `package_install_policy` from `deny` to `allow`. Nothing is
  installed until Package sources are enabled.
- Optional new `.env` settings: `SANDBOX_DEPENDENCY_CACHE_MAX_MB`, `PACKAGE_PROXY_UPSTREAM`, `ALERT_*`.

## [0.1.0] - 2026-11-24

First release candidate for an internet-connected single-host deployment.

### Added
- Engineering task workflow (LangGraph with Postgres checkpoints): repository analysis, issue investigation,
  planning with human approval, coding, sandboxed testing, self-review, merge request with approval.
- Per-user GitLab OAuth (no shared admin token) and local administrator sign-in.
- Isolated sandbox execution (network `none`, read-only root, non-root, dropped capabilities, resource limits).
- Configuration-driven AI: providers, models, versioned prompts, agent settings, execution profiles and policies
  edited in Administration and applied without restart.
- Repository intelligence: incremental indexing, hybrid code search, Code Intelligence UI.
- Administration and security: RBAC without privilege escalation, custom roles, session policy, sign-in lockout,
  rate limiting, audit viewer with export, security monitoring, secret scanning before commit, key rotation.
- Production readiness: operational Prometheus metrics, alert rules, provisioned Grafana dashboards (overview,
  agents, security), backup / restore / verify scripts, log rotation and worker health checks in docker compose,
  operations runbook, release packaging.

### Not yet included
- Offline (air-gapped) installation bundle (added in 0.2.0).
