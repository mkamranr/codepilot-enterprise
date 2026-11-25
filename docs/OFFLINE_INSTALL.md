# Installing CodePilot Enterprise in an air-gapped network

This guide installs CodePilot on a server with **no internet access**. The images are built on a connected machine and copied over as one offline bundle. The target server needs only Docker; it never contacts a registry, and the running system needs nothing from the internet.

At runtime CodePilot talks only to services inside your network:
- **your GitLab**
- **your LLM endpoint** (for example vLLM)
- **optionally, your package mirror** (Nexus, Artifactory) for project dependencies in sandboxes

For a server with internet access, [DEPLOYMENT.md](DEPLOYMENT.md) is simpler.

---

## 1. What you need

| Where | What |
|---|---|
| **Build machine** (connected) | Linux x86_64 with Docker 24+ and the compose plugin, git, about 30 GB free. It must be the same CPU architecture as the target server. |
| **Target server** (air-gapped) | The same as [DEPLOYMENT.md section 1](DEPLOYMENT.md#1-server-requirements): Linux x86_64, 4+ vCPU, 8+ GB RAM, 100 GB+ disk. Docker Engine 24+ with the compose plugin, installed from your internal package repository. `make` is recommended. |
| **Transfer** | A way to move one file of a few GB (typically 2-3 GB) into the network (approved media, a file transfer gateway, a diode). |
| **Inside the network** | GitLab reachable over HTTPS from the server. An OpenAI-compatible LLM endpoint. Optionally a package mirror for PyPI, npm, Maven or NuGet. |

---

## 2. Build the bundle (connected machine)

```bash
git clone https://github.com/mkamranr/codepilot-enterprise.git && cd codepilot-enterprise
git checkout v<version>              # or the commit you want to install
make offline-bundle                  # = scripts/offline/build-bundle.sh
```

The script:
1. builds the backend, web and four sandbox images;
2. pulls PostgreSQL, Redis, Qdrant, the Docker socket proxy, Prometheus, Alertmanager and Grafana;
3. checks that the backend image works with the network switched off (the code-intelligence grammars are baked in);
4. writes `dist/codepilot-enterprise-<version>-offline.tar` and its `.sha256` file.

The bundle contains:

| File | Contents |
|---|---|
| `images.tar.gz` | Every image the deployment needs (`docker save`) |
| `source.tar.gz` | The release: compose files, configuration, scripts, documentation |
| `install.sh` | The installer for the target server |
| `README.md` | This guide |
| `images.txt`, `image-ids.txt` | Image names and IDs, for your change records |
| `VERSION`, `SHA256SUMS` | Version and checksums of every file |

Options:
- `--no-build`: use images you built before.
- `--allow-dirty`: package uncommitted changes (testing only).

Scan the images with your container scanner before transfer if your process requires it. `images.txt` lists them.

---

## 3. Transfer and check

Copy both files into the network, then check them on the target server:
```bash
sha256sum -c codepilot-enterprise-<version>-offline.tar.sha256
tar -xf codepilot-enterprise-<version>-offline.tar
```

---

## 4. Install

```bash
sudo codepilot-enterprise-<version>-offline/install.sh
# options: --dir /opt/codepilot  --execution-dir /srv/codepilot/execution
```

The installer:
1. checks every file against `SHA256SUMS`, and stops if anything is incomplete or modified;
2. checks Docker and the compose plugin;
3. loads all images (`docker load`, which takes several minutes);
4. unpacks the release into `/opt/codepilot`;
5. creates `.env` with freshly generated `ENCRYPTION_KEY`, `SESSION_SECRET`, `POSTGRES_PASSWORD` and `GRAFANA_ADMIN_PASSWORD` (mode 600);
6. sets `COMPOSE_FILE=docker-compose.yml:docker-compose.offline.yml`. With this, every `docker compose` command uses `pull_policy: never`, so nothing is ever pulled;
7. creates the sandbox directory, owned by UID 1000;
8. runs the preflight check.

Then edit `/opt/codepilot/.env`. These are the settings the installer cannot guess:

| Variable | Value |
|---|---|
| `APP_URL` | The exact URL users open, e.g. `https://codepilot.corp.internal` |
| `ADMIN_PASSWORD` | The local administrator for the first sign-in (12+ characters) |
| `APP_ENV`, `COOKIE_SECURE` | HTTPS: keep `production` / `true`. HTTP trial: `staging` / `false` (see [DEPLOYMENT.md 4.3](DEPLOYMENT.md#43-https-or-a-quick-http-trial)) |
| `HTTP_PORT` | Host port of the UI (default 80; use e.g. 8080 behind your own TLS proxy) |
| `BOOTSTRAP_ADMIN_USERNAMES` | Optional: your GitLab username, so your GitLab login becomes Super Admin |
| `ALERT_*` | Optional: an internal SMTP relay or chat webhook for alerts ([OPERATIONS.md](OPERATIONS.md), "Alert delivery") |

**Back up `ENCRYPTION_KEY`** somewhere outside the server. Without it, stored GitLab tokens and API keys cannot be decrypted.

HTTPS: put your internal TLS terminator (nginx, HAProxy, F5) in front of `HTTP_PORT` as described in [DEPLOYMENT.md 4.3](DEPLOYMENT.md#43-https-or-a-quick-http-trial), Option 3. Disable buffering for the live-update streams.

---

## 5. Start and configure

```bash
cd /opt/codepilot
make preflight            # .env, images, compose configuration, sandbox directory, disk space
docker compose up -d      # migrations run automatically
make monitoring           # optional: Prometheus, Alertmanager, Grafana
docker compose ps
```

Then follow [DEPLOYMENT.md section 6](DEPLOYMENT.md#6-first-login-gitlab-and-ai-setup):
1. Sign in as the administrator.
2. Register CodePilot as an OAuth application in your GitLab and connect it (Admin Settings → Integrations → GitLab). For a GitLab with an internal CA, paste the CA certificate there.
3. Add your LLM endpoint (Admin Settings → Integrations → AI Providers) and assign models to the agents. Model discovery is optional: enter model ids by hand if the endpoint does not list them.
4. **Project dependencies:** in Admin Settings → Configuration → Execution → **Package sources**:
   - Enter your mirror URLs (Python index, npm registry, Maven mirror, NuGet source).
   - **Remove the public registries** from *Allowed hosts*; the mirror hosts are allowed automatically.
   - Paste your internal CA if the mirror uses one.
   - Turn the switch on.

   Without a mirror, leave Package sources off. Projects whose tests need packages then need a derived sandbox image that contains them (built on the connected machine, transferred with the next bundle).

Quick check that nothing reaches the internet: the `package-proxy` log lists every connection the dependency step made, and refuses hosts that are not allowed.
```bash
docker compose logs package-proxy | grep package_proxy.connect
```

---

## 6. Upgrades

1. Build the bundle of the new version on the connected machine (section 2) and transfer it.
2. On the server, take a backup and check it:
   ```bash
   cd /opt/codepilot
   make backup && make restore-verify FROM=/var/backups/codepilot/<new folder>
   ```
3. Run the new installer. It detects the existing installation and keeps `.env`; only `CODEPILOT_VERSION` is updated.
   ```bash
   sudo /path/to/codepilot-enterprise-<new>-offline/install.sh
   ```
4. Start the new version, and the monitoring stack if you use it:
   ```bash
   docker compose up -d
   make monitoring
   ```
5. Read `CHANGELOG.md` for new settings. Compare `.env` with the new `.env.example` (`diff <(grep -o '^[A-Z_]*=' .env.example) <(grep -o '^[A-Z_]*=' .env)`) and add any new variables you want to change from their defaults.

The installer replaces the files of the release in `/opt/codepilot`. Keep local changes in `.env`, or in a `docker-compose.override.yml` that you add to `COMPOSE_FILE` (`COMPOSE_FILE=docker-compose.yml:docker-compose.offline.yml:docker-compose.override.yml`). Local edits to files of the release, such as `infrastructure/nginx/nginx.conf`, are overwritten; note them before upgrading.

Old images stay on the server until you remove them with `docker image prune` after a successful upgrade. Keep the previous bundle until the new version has run for a while: rolling back is the old bundle's `install.sh`, plus a database restore if the schema changed.

---

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| `checksum mismatch` | The transfer corrupted or truncated a file. Copy the bundle again and check the `.sha256` before unpacking |
| `image missing` in preflight | The images were not loaded. Run `gunzip -c images.tar.gz \| docker load` from the bundle directory |
| `pull access denied` or a registry timeout on `docker compose up` | `COMPOSE_FILE` is missing from `.env`. Add `COMPOSE_FILE=docker-compose.yml:docker-compose.offline.yml` |
| `exec format error` | The bundle was built on another CPU architecture. Build it on an x86_64 machine |
| Code Intelligence finds files but no symbols | The backend image is missing the grammars (built before 0.2.0). `make preflight` reports it; use a current bundle |
| Dependency step: `403 ... not an allowed package source` | The mirror host is missing. Check the mirror URLs and *Allowed hosts* in Package sources |
| Anything else | [DEPLOYMENT.md, section 9](DEPLOYMENT.md#9-troubleshooting) applies unchanged |
