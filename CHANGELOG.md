# Changelog

Versions follow [Semantic Versioning](https://semver.org). The version lives in `VERSION`; image tags use it
(`CODEPILOT_VERSION`). Upgrade steps are in `docs/OPERATIONS.md` ("Upgrades").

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
- Offline (air-gapped) installation bundle - planned once the platform is complete.
