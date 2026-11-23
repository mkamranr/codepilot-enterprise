# Deploying CodePilot Enterprise to a server

This guide takes the source from this repository to a running instance on one Linux server. It then shows how to watch tasks run.

The guide has two paths:
- **Path A (connected server):** the server can reach Docker Hub, PyPI and npm while you build.
- **Path B (air-gapped server):** you build the images on a connected machine and carry them in.

Both paths end at section 4.

---

## 1. Server requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Linux x86_64 (Ubuntu 22.04/24.04, RHEL 9) | same |
| CPU / RAM | 4 vCPU / 8 GB | 8 vCPU / 16 GB+ (sandboxes run tests in parallel) |
| Disk | 40 GB | 100 GB+ (repository clones, sandbox workspaces, Postgres) |
| Software | Docker Engine 24+ with the Compose v2 plugin, git, make | same |

Network reachability from the server:
- **GitLab** (HTTPS). The workflow worker clones and pushes with the signed-in user's OAuth token.
- **The vLLM / OpenAI-compatible endpoint.**
- **Browsers → server** on `HTTP_PORT` (default 80), or through your TLS reverse proxy.

Install Docker on Ubuntu if it is missing (connected server):
```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # log out and back in
docker compose version          # must print v2.x
```

---

## 2A. Get the source and build on the server (connected)

```bash
sudo mkdir -p /opt/codepilot && sudo chown $USER /opt/codepilot
git clone https://github.com/mkamranr/codepilot-enterprise.git /opt/codepilot
cd /opt/codepilot

docker compose build      # backend + web images (pulls python/node/nginx base images)
make sandbox-images       # codepilot/sandbox-{python,node,dotnet,java}:1.0
docker compose pull --ignore-buildable postgres redis qdrant docker-proxy
```

`git clone` of a private repository needs credentials: a GitHub personal access token or a deploy key. If you'd rather not use either, use the copy method from 2B: `git archive` or `scp`.

## 2B. Build elsewhere, carry into an air-gapped server

On a **connected** Linux machine with Docker:
```bash
git clone https://github.com/mkamranr/codepilot-enterprise.git && cd codepilot-enterprise
make images save-images                         # writes codepilot-images-0.1.0.tar
git archive --format=tar.gz -o codepilot-src.tar.gz HEAD
```
Copy `codepilot-images-0.1.0.tar` and `codepilot-src.tar.gz` to the server (scp, USB, file transfer appliance). Then:
```bash
sudo mkdir -p /opt/codepilot && sudo chown $USER /opt/codepilot
tar -xzf codepilot-src.tar.gz -C /opt/codepilot
cd /opt/codepilot
docker load -i /path/to/codepilot-images-0.1.0.tar
docker images | grep -E "codepilot|postgres|redis|qdrant|socket-proxy"   # all present
```
The stack never pulls at runtime, and sandbox images use `pull_policy: never`. Every image must already be loaded on the server.

---

## 3. (Optional) Monitoring images

Prometheus and Grafana only run with `--profile monitoring`. For Path B, add their images to the tar:
```bash
docker pull prom/prometheus:v2.55.1 grafana/grafana:11.3.1
docker save -o monitoring.tar prom/prometheus:v2.55.1 grafana/grafana:11.3.1
```

---

## 4. Configure

### 4.1 Sandbox workspace directory
The sandbox worker copies each test run here and bind-mounts it into a locked-down container that runs as UID 1000:
```bash
sudo mkdir -p /srv/codepilot/execution
sudo chown 1000:1000 /srv/codepilot/execution
```

### 4.2 GitLab OAuth application
In GitLab, open **Admin Area → Applications → New application**. A group-level application also works.
- **Redirect URI:** `<APP_URL>/api/v1/auth/gitlab/callback`, for example `https://codepilot.corp.example/api/v1/auth/gitlab/callback`
- **Confidential:** yes
- **Scopes:** `api`, `read_user`

Copy the Application ID and Secret.

### 4.3 `.env`
```bash
cp .env.example .env
python3 -c "import secrets; [print(n+'='+secrets.token_urlsafe(32)) for n in ('ENCRYPTION_KEY','SESSION_SECRET','POSTGRES_PASSWORD')]"
```
Paste the three generated values into `.env`, then set:

| Variable | Value |
|---|---|
| `APP_URL` | Exact URL users type in the browser, e.g. `https://codepilot.corp.example` (no trailing slash) |
| `ENCRYPTION_KEY`, `SESSION_SECRET`, `POSTGRES_PASSWORD` | generated above. **Back up `ENCRYPTION_KEY`**: without it, stored GitLab tokens and provider keys cannot be decrypted |
| `GITLAB_BOOTSTRAP_BASE_URL` | e.g. `https://gitlab.corp.example` |
| `GITLAB_BOOTSTRAP_CLIENT_ID` / `_CLIENT_SECRET` | from 4.2 |
| `GITLAB_BOOTSTRAP_VERIFY_SSL` | `true`. If GitLab uses an internal CA, keep `true` and paste the CA in Admin Settings → Integrations → GitLab after first login |
| `BOOTSTRAP_ADMIN_USERNAMES` | your GitLab username, e.g. `mkamranr`. Empty means the first person to log in becomes Super Admin |
| `EXECUTION_DATA_HOST_DIR` | `/srv/codepilot/execution` (from 4.1) |
| `HTTP_PORT` | port nginx publishes on the host (default 80) |

### 4.4 HTTPS
With `APP_ENV=production`, the app **refuses to start** unless `COOKIE_SECURE=true`, so sessions only work over HTTPS. Choose one:

- **Recommended:** put the server behind your existing TLS load balancer or reverse proxy. Forward to `http://<server>:HTTP_PORT` and pass `X-Forwarded-Proto`/`Host` headers. SSE endpoints (`/api/v1/.../stream`) must not be buffered; for nginx use `proxy_buffering off; proxy_read_timeout 1h;`.
- **Quick trial over plain HTTP only** (internal test box, never for real users): set `APP_ENV=staging` and `COOKIE_SECURE=false`, and use an `http://` `APP_URL` and GitLab redirect URI.

---

## 5. Start

```bash
docker compose up -d                     # migrate runs first, then backend/worker/scheduler/sandbox-worker/nginx
# with monitoring:  docker compose --profile monitoring up -d   (Grafana on :3000)
docker compose ps                        # every service "running"; "migrate" exited 0
curl -s http://localhost:${HTTP_PORT:-80}/health        # {"status":"ok",...}
curl -s http://localhost:${HTTP_PORT:-80}/api/v1/health/ready
```
If a service keeps restarting, run `docker compose logs <service>`. The most common cause is a startup refusal listing the missing secret.

---

## 6. First login and AI setup

1. Open `APP_URL` and click **Sign in with GitLab**. You land on the Dashboard as Super Admin.
2. **Admin Settings → Integrations → AI Providers → Add provider:**
   - Type: OpenAI-compatible.
   - Base URL: `http://<vllm-host>:8000/v1`.
   - API key: only if your vLLM requires one.
   - Paste a CA certificate if the endpoint uses an internal CA.

   Click **Test connection**.
3. **Model Profiles:** create one per served model. Set the model id exactly as vLLM serves it, plus the context window and whether it supports structured output.
4. **Admin Settings → Configuration → Agent Settings:** assign the model profile to each agent. Prompts, limits and allowed tools are edited here too; changes apply on the next agent step without a restart.
5. Optional check from the server:
   ```bash
   docker compose run --rm --no-deps -v "$PWD/scripts:/scripts:ro" backend \
     python /scripts/development/llm_smoke.py --base-url http://<vllm-host>:8000/v1
   ```
   It reports whether the model returns valid structured output.
6. **Execution profiles** (Configuration → Execution) point at the sandbox images. Check that the image of each language you use is loaded (`docker images | grep sandbox`). If your tests need dependencies, build a derived image from `infrastructure/docker/sandbox/<lang>/Dockerfile`, because sandboxes have no network.

---

## 7. Run a task and watch the progress

1. **Projects → New Project:** pick a GitLab repository you have Developer+ access to. It appears in your workspace.
2. Open the project, then either:
   - go to the **Issues** tab and click **Start AI task** on an issue, or
   - use **New task** and follow the wizard (Project → Task details → Branch → Governance → Review & Start).
3. You are taken to **Task Details**, the main screen for watching a task:
   - **Workflow timeline** (left) updates live over SSE. It runs Analysis → Investigation → Architecture → Plan → *Approval* → Coding → Testing → Review → *MR approval* → Merge request, and shows the iteration count for fix loops.
   - **Execution panel:** current agent, model, elapsed time, tokens used against the budget.
   - **Tabs:**
     - **Plan:** approve, edit or request changes when the approval banner appears.
     - **Changes:** Monaco diff per file.
     - **Tests:** sandbox runs and failures.
     - **Review:** findings.
     - **Agents:** per-agent executions.
     - **Logs:** live, filterable, secrets redacted.
4. **Approvals** (sidebar badge) lists everything waiting for you. **Dashboard**, **Agents** (who is busy now) and **Activity** give the cross-task view. **Reports** shows the trends.
5. Once the MR approval is given, the merge request is created in GitLab with the user's own identity. The MR link appears in the Task Details header.

Server-side view of the same progress:
```bash
docker compose logs -f backend worker sandbox-worker      # or: make logs
docker compose logs -f worker | grep <task-id>
docker ps --filter "label=codepilot.sandbox"              # sandbox containers while tests run (short-lived)
```

---

## 8. Operations

**Update to a new version**
```bash
cd /opt/codepilot && git pull               # Path B: extract the new source tar and docker load the new images
docker compose build && make sandbox-images # Path A only
docker compose up -d                        # migrations run automatically via the migrate service
```
Running tasks resume from their last LangGraph checkpoint after a restart. The scheduler re-enqueues stalled ones. You can also trigger recovery from Admin Settings → Configuration → General.

**Backup**
```bash
docker compose exec -T postgres pg_dump -U codepilot codepilot | gzip > codepilot-$(date +%F).sql.gz
```
Keep `.env` (especially `ENCRYPTION_KEY`) with the backup. Repository clones and sandbox workspaces are disposable.

**Restore:** `gunzip -c backup.sql.gz | docker compose exec -T postgres psql -U codepilot codepilot`

**Stop:** `docker compose down`. Data volumes are kept; `down -v` deletes them.

---

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| backend exits with `Refusing to start in production: ...` | Missing/short `SESSION_SECRET`/`ENCRYPTION_KEY`, or `COOKIE_SECURE=false`. See 4.3 and 4.4 |
| GitLab says *redirect URI invalid* | The GitLab app's redirect URI must equal `${APP_URL}/api/v1/auth/gitlab/callback` exactly (scheme, host, port) |
| Login succeeds but you bounce back to the login page | Secure cookie over plain HTTP. Serve over HTTPS, or use the trial settings in 4.4 |
| `SSL: CERTIFICATE_VERIFY_FAILED` to GitLab or vLLM | Paste the internal CA PEM in the GitLab instance or AI provider settings. Avoid disabling verification |
| Live timeline doesn't update until refresh | Your front proxy buffers SSE. Add `proxy_buffering off` and a long read timeout |
| Testing stage fails with *image not found* | Load or build the sandbox image named in the execution profile (`make sandbox-images`) |
| Testing stage fails with *permission denied* in the workspace | `EXECUTION_DATA_HOST_DIR` is not owned by `1000:1000` (4.1) |
| Tests fail because packages can't be downloaded | Sandboxes have no network by design. Bake dependencies into a derived sandbox image or use an internal mirror |
| Agent step fails with `LLMProviderError` | Use Test connection under Integrations. Check that the model id matches what vLLM serves and that the context window is set correctly |
| Push/MR rejected (403) | The signed-in user needs Developer+ on the project, and the target branch must not be protected against them |
