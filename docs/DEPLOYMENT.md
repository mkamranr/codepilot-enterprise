# Deploying CodePilot Enterprise to a server

This guide builds and runs CodePilot Enterprise on one Linux server with internet access. All images are built on the server from this repository. It then shows how to run a task and watch its progress.

> For an air-gapped network (images built on a connected machine and installed from an offline bundle), follow [OFFLINE_INSTALL.md](OFFLINE_INSTALL.md) instead.

---

## 1. Server requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Linux x86_64 (Ubuntu 22.04/24.04, RHEL 9) | same |
| CPU / RAM | 4 vCPU / 8 GB | 8 vCPU / 16 GB+ (sandboxes run tests in parallel) |
| Disk | 40 GB | 100 GB+ (images, repository clones, sandbox workspaces, Postgres) |
| Software | Docker Engine 24+ with the Compose v2 plugin, git, make | same |

The server must be able to reach:
- **the internet** while building: Docker Hub, ghcr.io, PyPI, npm, and the Debian/Alpine package mirrors.
- **your GitLab** over HTTPS. The worker clones and pushes with each signed-in user's own OAuth token.
- **package registries** (PyPI, npm, Maven Central, NuGet) or your internal mirror, only if you enable project dependencies in sandboxes (6.6). Only the `package-proxy` service connects to them, and only to the hosts you allow.
- **your LLM endpoint** (vLLM or any other OpenAI-compatible server).

Users' browsers must be able to reach the server on `HTTP_PORT` (default 80), or reach your HTTPS reverse proxy in front of it.

### Install Docker, git and make (Ubuntu)
```bash
sudo apt-get update && sudo apt-get install -y git make curl python3 openssl
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER        # then log out and back in
docker compose version               # must print v2.x
```
On RHEL, install Docker from the official Docker repository (`dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo`). Then run `sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin git make` and `sudo systemctl enable --now docker`.

---

## 2. Get the source

The repository is private, so the server needs credentials:
- **Personal access token:** create a fine-grained GitHub token with read access to `codepilot-enterprise`. Use it as the password when git asks.
- **Deploy key:** run `ssh-keygen -t ed25519`, add the public key under the repo's *Settings → Deploy keys*, then clone with `git@github.com:mkamranr/codepilot-enterprise.git`.

```bash
sudo mkdir -p /opt/codepilot && sudo chown $USER /opt/codepilot
git clone https://github.com/mkamranr/codepilot-enterprise.git /opt/codepilot
cd /opt/codepilot
```

---

## 3. Build the images

```bash
docker compose build        # codepilot/backend and codepilot/web (Python deps via uv, frontend via npm)
make sandbox-images         # codepilot/sandbox-{python,node,dotnet,java}:1.0 - containers that run repo tests
docker compose pull postgres redis qdrant docker-proxy
```
The first build takes a few minutes. Sandbox images are never pulled automatically; they must exist locally, which `make sandbox-images` takes care of. If you only work with some languages, you can build just those:
```bash
docker build -t codepilot/sandbox-python:1.0 infrastructure/docker/sandbox/python
```

---

## 4. Configure

### 4.1 Sandbox workspace directory
The sandbox worker copies each test run here. It then bind-mounts the copy into a locked-down container: no network, read-only root filesystem, running as UID 1000.
```bash
sudo mkdir -p /srv/codepilot/execution
sudo chown 1000:1000 /srv/codepilot/execution
```

### 4.2 `.env`
Create `.env` and write fresh random secrets into it (run once, from `/opt/codepilot`):
```bash
cp .env.example .env
chmod 600 .env                     # only your user can read the secrets
for k in ENCRYPTION_KEY SESSION_SECRET POSTGRES_PASSWORD GRAFANA_ADMIN_PASSWORD; do
  v=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
  sed -i "s|^$k=.*|$k=$v|" .env
done
grep -E '^(ENCRYPTION_KEY|SESSION_SECRET|POSTGRES_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .env   # each must have a value
```
Each value is 43 URL-safe characters (32 random bytes). Don't re-run the loop after the first start: a new `ENCRYPTION_KEY` makes stored secrets unreadable, and a new `POSTGRES_PASSWORD` no longer matches the existing database.

| Secret | Used for | Requirement |
|---|---|---|
| `ENCRYPTION_KEY` | Encrypts GitLab tokens, the GitLab OAuth client secret and LLM API keys in the database | Required in production. **Back it up**: if it is lost, those secrets can't be decrypted and must be re-entered |
| `SESSION_SECRET` | Signs session and CSRF cookies | At least 32 characters in production. Changing it signs everyone out |
| `POSTGRES_PASSWORD` | The database password | Required by `docker-compose.yml`. Keep it URL-safe (the generated value is) |
| `GRAFANA_ADMIN_PASSWORD` | Grafana `admin` login | Only used with the monitoring stack |
| `ADMIN_PASSWORD` | The local administrator (below) | At least 12 characters; choose it yourself |

With `APP_ENV=production`, the backend **refuses to start** if `ENCRYPTION_KEY` is missing, `SESSION_SECRET` is shorter than 32 characters, `ADMIN_PASSWORD` is shorter than 12, or `COOKIE_SECURE=false`. The error names the setting.

Then edit `.env` (`nano .env`) and set:

| Variable | Value |
|---|---|
| `APP_URL` | The exact URL users open, e.g. `https://codepilot.example.com` (no trailing slash) |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | the local administrator for your first sign-in (password at least 12 characters). The account is created at startup; change the password later in the UI |
| `BOOTSTRAP_ADMIN_USERNAMES` | optional: your GitLab username, e.g. `mkamranr`, so your GitLab login also becomes Super Admin. Otherwise the local admin assigns roles in Admin Settings → Users & Access |
| `EXECUTION_DATA_HOST_DIR` | `/srv/codepilot/execution` (from 4.1) |
| `HTTP_PORT` | host port nginx listens on (default `80`; use e.g. `8080` if port 80 is taken) |

GitLab does **not** need to be configured in `.env`. Leave `GITLAB_BOOTSTRAP_*` empty and configure GitLab in the UI after the first sign-in (section 6).

### 4.3 HTTPS or a quick HTTP trial
With `APP_ENV=production`, the app **refuses to start** unless `COOKIE_SECURE=true`, so sessions only work over HTTPS. Pick one of the options below.

**Option 1: HTTP trial (fastest, for a test server only).** In `.env`:
```
APP_ENV=staging
COOKIE_SECURE=false
APP_URL=http://<server-ip-or-name>
```
The GitLab redirect URI is then `http://<server-ip-or-name>/api/v1/auth/gitlab/callback` (include the port if `HTTP_PORT` isn't 80).

**Option 2: HTTPS with Caddy (automatic Let's Encrypt certificate).** You need a DNS name pointing to the server and ports 80 and 443 open.
1. In `.env`, set `HTTP_PORT=8080` and `APP_URL=https://codepilot.example.com`.
2. Install Caddy by following https://caddyserver.com/docs/install (on Ubuntu, use the official apt repository).
3. Put this in `/etc/caddy/Caddyfile`:
   ```
   codepilot.example.com {
       reverse_proxy 127.0.0.1:8080 {
           flush_interval -1      # stream live task events (SSE) without buffering
       }
   }
   ```
4. Run `sudo systemctl reload caddy`.

**Option 3: an existing load balancer or nginx.** Forward to `http://<server>:HTTP_PORT` and pass the `Host`, `X-Forwarded-For` and `X-Forwarded-Proto` headers. For the `/api/v1/.../stream` paths, disable buffering: in nginx, `proxy_buffering off; proxy_read_timeout 1h;`.

**Client addresses.** Sign-in rate limits, account lockout reports and the audit log use the client's address. The bundled nginx trusts `X-Forwarded-For` only from a proxy on the same host (Options 2 and 3 on the server itself). If your load balancer runs on another machine, add its address as another `set_real_ip_from` line at the top of `infrastructure/nginx/nginx.conf` and rebuild the web image; otherwise every user appears to come from the load balancer.

---

## 5. Start

```bash
docker compose up -d
```
Startup order:
1. `migrate` applies the database schema and exits.
2. `backend` (API), `worker` (LangGraph workflows), `scheduler` (recovery and maintenance), `sandbox-worker` (test runs) and `nginx` start.

Check it:
```bash
docker compose ps                                       # all running; "migrate" exited (0)
curl -s http://localhost:${HTTP_PORT:-80}/health        # through nginx: database, Redis, optional integrations
docker compose exec backend python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
```
If a service keeps restarting, run `docker compose logs <service>`. The usual cause is a startup refusal that names the missing or weak setting.

To start the optional monitoring stack, run `make monitoring` (= `docker compose --profile monitoring up -d`). It starts Prometheus, Alertmanager and Grafana. Grafana runs on port 3000; sign in as `admin` with `GRAFANA_ADMIN_PASSWORD`.

Alerts always appear as notifications for administrators inside CodePilot. To also receive them by e-mail, Slack, Teams or a webhook, set the `ALERT_*` variables in `.env`. Then run `make alerts-reload` and `make alerts-test` ([OPERATIONS.md](OPERATIONS.md), "Alert delivery").

**Take a first backup** once everything is up, and check that it restores:
```bash
make backup                                           # prints the backup folder, e.g. /var/backups/codepilot/20261124-101500
make restore-verify FROM=/var/backups/codepilot/<folder>   # restores into a scratch database; the live system is untouched
```
Copy the backup folder (it includes `.env`) off the server. Schedule nightly backups with cron as described in [OPERATIONS.md](OPERATIONS.md) section 3.

---

## 6. First login, GitLab and AI setup

### 6.1 Sign in as administrator
Open `APP_URL`. Until GitLab is set up, the login page shows only **Administrator sign in**. Use `ADMIN_USERNAME`/`ADMIN_PASSWORD` from `.env`, then change the password via the user menu (bottom left) → **Change password**.

The local administrator can configure everything, but it has no GitLab identity. To browse repositories or run tasks, you sign in with GitLab (6.3), because every GitLab action uses the signed-in user's own token.

### 6.2 Configure GitLab sign-in
1. In GitLab, open **Admin Area → Applications → New application**. A group or user application also works.
   - **Redirect URI:** shown in CodePilot under Admin Settings → Integrations → GitLab ("Redirect URI (register in GitLab)"). It is `<APP_URL>/api/v1/auth/gitlab/callback`.
   - **Confidential:** yes. **Scopes:** `api`, `read_user`.
2. In CodePilot, go to **Admin Settings → Integrations → GitLab** and fill in:
   - GitLab URL
   - Application ID and secret
   - a custom CA certificate, if GitLab uses an internal CA
3. Switch **Enable GitLab sign-in** on, then click **Update configuration** and **Test connection**.

Turning the switch off hides the GitLab button and stops GitLab operations; only the local administrator can then sign in. CodePilot refuses to disable it when no local administrator exists, so you can't lock yourself out.

### 6.3 Sign in with GitLab
Sign out and click **Continue with GitLab**. If your username is in `BOOTSTRAP_ADMIN_USERNAMES`, you're Super Admin. Otherwise, sign in as the administrator again and grant your GitLab user a role in **Admin Settings → Users & Access**. The administrator form stays available behind **Sign in as administrator** on the login page.

### 6.4 Security settings
Review these once, then whenever your policies change. Every change is versioned and written to the audit log.
- **Admin Settings → Configuration → Security & Policies:**
  - **Sign-in & sessions:** session lifetime, idle timeout, maximum sessions per user, and lockout after failed password sign-ins.
  - **Security policy:** secret scanning, protected branches, sensitive files, approvals for dependency, migration and security changes, sandbox network access (*Ask* means each networked run needs an approval), per-user task limit and allowed GitLab groups/projects.
- **Admin Settings → Configuration → General:**
  - **Allow new users:** turn it off to stop first-time GitLab users being created automatically.
  - **Maintenance mode:** only administrators can start tasks.
  - Organization-wide concurrent task limit.
- **Users & Access:**
  - Assign roles, disable accounts, unlock locked accounts and end sessions.
  - **Roles & Permissions:** build custom roles from individual permissions. You can only grant permissions you hold yourself. Only a Super Admin can change a Super Admin, and the last Super Admin cannot be removed.
- **Audit Logs:**
  - Filter and export (CSV/JSON) the audit trail.
  - **Security monitoring** shows failed sign-ins, lockouts, permission denials, rate-limited requests, commits blocked by secret scanning, privileged accounts and encryption-key status.
- **Your account:** every user can see their signed-in browsers under the account menu → **Active sessions** and sign the others out.

### 6.5 AI setup
1. **Admin Settings → Integrations → AI Providers → Add provider:**
   - Type: OpenAI-compatible.
   - Base URL: e.g. `http://<vllm-host>:8000/v1`.
   - API key, if your endpoint needs one.

   Click **Test connection**.
2. **Model Profiles:** add one per model. Use the model id exactly as the server serves it. Set the context window and whether the model supports structured output.
3. **Admin Settings → Configuration → Agent Settings:** assign a model profile to each agent. Prompts, limits and tools are also edited here; changes apply at the next agent step with no restart.
4. Optional: check the model from the server:
   ```bash
   docker compose run --rm --no-deps -v "$PWD/scripts:/scripts:ro" backend \
     python /scripts/development/llm_smoke.py --base-url http://<vllm-host>:8000/v1
   ```
   It reports whether the model returns valid structured output.
5. **Repository indexing (optional but recommended):** to turn on semantic code search, serve an embedding model
   from vLLM, e.g. `vllm serve BAAI/bge-m3 --task embed`. Add it as a model profile, then select it in
   **Admin Settings → Configuration → Repository Indexing**. Without one, keyword, symbol, file and dependency
   search still work. Then open a project → **Code Intelligence** → **Index branch**. Optionally set an
   auto-refresh interval so indexed branches stay current. Indexes are stored in Postgres and the `qdrant`
   service, and later runs only process changed files.
6. **Configuration → Execution:** the execution profiles point at the sandbox images built in step 3. Tests always run without network. For projects whose tests need packages, see 6.6.

### 6.6 Project dependencies in sandboxes
Most projects need their own packages to run their tests (for example the libraries in `requirements.txt` or `package.json`). CodePilot installs them in a separate **dependency step** before the tests, then caches them per project. It is off by default, because it gives sandboxes limited network access.

1. Open **Admin Settings → Configuration → Execution → Package sources** and turn on **Install project dependencies in sandboxes**.
2. **Allowed hosts** lists the public registries by default: `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`, Maven Central and NuGet. If you have an internal mirror (Nexus, Artifactory), enter its URLs under the mirror fields and remove the public hosts.
3. If the mirror or a TLS-inspecting proxy uses an internal CA, paste it under **CA certificate**. Behind a corporate proxy, also set `PACKAGE_PROXY_UPSTREAM=http://proxy.corp:8080` in `.env` and run `docker compose up -d package-proxy`.
4. **Save.** The next test run installs the dependencies. Later runs reuse them from the cache while the manifests and lock files are unchanged.

The built-in profiles install from:

| Profile | When the repository has | Command |
|---|---|---|
| Python | `requirements.txt`, `requirements-dev.txt`, `requirements-test.txt` | `python -m pip install --user -r <file>` |
| Node.js | `package-lock.json` / only `package.json` | `npm ci --ignore-scripts` / `npm install --ignore-scripts` (skipped if `node_modules` is committed) |
| .NET | `*.sln` or `*.csproj` | `dotnet restore` |
| Java | `pom.xml` | `mvn dependency:go-offline` |

How it stays isolated:
- The dependency step runs in a sandbox container whose only network is an internal Docker network.
- On that network, the only reachable service is `package-proxy`, which connects only to the allowed hosts. Everything else is refused and logged.
- The tests then run in a new container with **no network**, as before.
- The Task Details **Tests** tab shows the dependency step as its own row (`dependencies`), including its output.

To change the commands, edit a profile (**Execution profiles → Edit**): `dependency_commands`, `dependency_paths` (cached folders) and `dependency_key_files` (what invalidates the cache). Set a profile's `package_install_policy` to `approval` to have a person approve each install, or `deny` to switch it off for that profile. Details, the cache and Maven caveats: [OPERATIONS.md](OPERATIONS.md), section 11.

Projects that need system packages or a different runtime version still need a derived sandbox image. Base it on `infrastructure/docker/sandbox/<lang>/Dockerfile`, then point the profile's `image` at it.

---

## 7. Run a task and watch the progress

For the first task, pick a small repository. If its tests need packages, enable project dependencies first (6.6).

1. **Projects → New Project:** pick a GitLab repository where you have Developer access or higher.
2. Open the project, then either:
   - go to the **Issues** tab and click **Start AI task** on an issue, or
   - click **New task** and follow the wizard (Project → Task details → Branch → Governance → Review & Start).
3. **Task Details** opens. It updates live:
   - **Workflow timeline:** Analysis → Investigation → Architecture → Plan → *Plan approval* → Coding → Testing → Review → *MR approval* → Merge request. Each stage shows its state and duration, and fix loops show an iteration count.
   - **Execution panel:** current agent, model, elapsed time, and tokens used against the budget.
   - **Tabs:**
     - **Plan:** approve, edit or request changes when the approval banner appears.
     - **Changes:** a diff of each changed file.
     - **Tests:** sandbox runs and failures.
     - **Review:** findings.
     - **Agents:** per-agent runs.
     - **Logs:** live and filterable, with secrets redacted.
4. Other views:
   - **Approvals** (sidebar badge) lists everything waiting for you.
   - **Dashboard** and **Agents** show what's running now.
   - **Activity** is the event feed; **Reports** shows trends.
5. After the MR approval, the merge request is created in GitLab under your own identity, and its link appears in the Task Details header.

Follow the same progress from the server:
```bash
make logs                                            # = docker compose logs -f backend worker sandbox-worker
docker compose logs -f worker | grep <task-id>
docker ps --filter "label=codepilot.sandbox"         # sandbox containers while tests run
```

---

## 8. Operations

Day-2 operations are in **[OPERATIONS.md](OPERATIONS.md)**:
- monitoring dashboards and alerts
- backups, restore checks and restores
- upgrades, scaling, recovery after restarts, key rotation
- an incident checklist

The essentials:

```bash
make backup                                   # PostgreSQL dump + .env copy -> /var/backups/codepilot/...
make restore-verify FROM=<backup dir>         # test a backup without touching the live system
make monitoring                               # Prometheus + Grafana (dashboards provisioned automatically)

git pull && docker compose build && make sandbox-images && docker compose up -d   # update (back up first)
```

Running tasks resume from their last LangGraph checkpoint after any restart, and the scheduler re-queues stalled
tasks. Keep `.env` (especially `ENCRYPTION_KEY`) with your backups. Without it, stored GitLab tokens and API keys
cannot be decrypted.

**Stop:** `docker compose down`. Data volumes are kept; `docker compose down -v` deletes them.

---

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| backend exits with `Refusing to start in production: ...` | Missing or short `SESSION_SECRET`/`ENCRYPTION_KEY`, or `COOKIE_SECURE=false` while `APP_ENV=production` (see 4.3) |
| `docker compose build` fails downloading packages | Check the server's outbound internet, proxy and DNS. Behind a corporate proxy, configure Docker's proxy (`~/.docker/config.json` `proxies`) |
| Login page says no administrator account exists | Set `ADMIN_PASSWORD` (12+ characters) in `.env` and run `docker compose up -d` again; the account is created at startup |
| Forgot the administrator password | `docker compose exec backend python -m app.manage reset-admin-password` (also clears a lockout) |
| *This account is temporarily locked* | Too many failed password sign-ins. Wait for the lockout to expire, unlock it in **Users & Access**, or run `reset-admin-password` |
| *New accounts are not being accepted* at GitLab sign-in | **Allow new users** is off (Configuration → General). Turn it on, or list the user in `BOOTSTRAP_ADMIN_USERNAMES` |
| Users are signed out sooner than expected | Session lifetime or idle timeout under Security & Policies → Sign-in & sessions |
| `429 Too many requests` | Default per-session limit (`RATE_LIMIT_DEFAULT`) or a stricter endpoint limit. If every user hits the sign-in limit together, client addresses are not reaching the app; see *Client addresses* in 4.3 |
| Task fails with `secret_detected` | Secret scanning found a credential in the changes before commit (finding and line are in the task timeline). Nothing was pushed. Remove it from the code and retry |
| You cannot change a role or user (*privilege_escalation*) | You can only grant permissions you hold, and only Super Admins manage Super Admins. Ask a Super Admin |
| GitLab says *The redirect URI included is not valid* | The redirect URI in GitLab must equal `${APP_URL}/api/v1/auth/gitlab/callback` exactly (scheme, host, port) |
| Login succeeds but you return to the login page | Secure cookie over plain HTTP. Use HTTPS, or the HTTP trial settings in 4.3 |
| `CERTIFICATE_VERIFY_FAILED` to GitLab or the LLM | Paste the CA certificate (PEM) in the GitLab instance or AI provider settings |
| Timeline only updates after a page refresh | The front proxy is buffering SSE; see the options in 4.3 |
| Testing stage fails: *image not found* | Run `make sandbox-images`, or build the image named in the execution profile |
| Testing stage fails: *permission denied* in the workspace | `EXECUTION_DATA_HOST_DIR` isn't owned by `1000:1000` (4.1) |
| Tests fail with *ModuleNotFoundError* / *Cannot find module* | The project's dependencies are not installed. Enable Package sources (6.6). The task timeline says *Project dependencies are not installed* when they are off |
| Dependency step fails with `403 ... is not an allowed package source` | The registry or a download host is missing from **Allowed hosts**. `docker compose logs package-proxy` shows every refused host |
| Dependency step fails with SSL / certificate errors | An internal mirror or TLS-inspecting proxy: paste its CA under Package sources → CA certificate (pip, npm), or use a derived image (Java, .NET) |
| Dependency step times out behind a corporate proxy | Set `PACKAGE_PROXY_UPSTREAM` in `.env` and run `docker compose up -d package-proxy` |
| Alerts appear in CodePilot but no e-mail or chat message arrives | Check `docker compose logs alertmanager-config` (which channels are configured) and `docker compose logs alertmanager` (delivery errors), then run `make alerts-test` |
| Agent step fails with `LLMProviderError` | Run *Test connection* under Integrations. Check that the model id matches what the server serves and the context window is right |
| Indexing shows "Semantic search off" | No embedding model is assigned (Admin Settings → Configuration → Repository Indexing), or the selected model doesn't serve `/v1/embeddings`. Keyword/symbol search still works |
| Index run failed: "No connected GitLab account" | Index runs use the requesting user's GitLab token. The local administrator has none, so sign in with GitLab to index |
| Push or MR rejected (403) | The signed-in user needs Developer access or higher, and the target branch must not be protected against them |

### Asking for help
If something doesn't work, collect:
```bash
docker compose ps
docker compose logs <service> --tail 100      # backend, worker, sandbox-worker, migrate or nginx
```
plus what you clicked and the exact error message (or the task id from Task Details). **Never share `.env`, keys, tokens or passwords**; the logs redact secrets, but check before you send them.
