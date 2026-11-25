#!/usr/bin/env bash
# Install or upgrade CodePilot Enterprise from the offline bundle. Needs Docker Engine with the compose plugin on
# the target host, and no internet access.
#
#   sudo ./install.sh [--dir /opt/codepilot] [--execution-dir /srv/codepilot/execution] [--skip-load]
#
# First install: loads the images, unpacks the release into --dir, creates .env with generated secrets, prepares
# the sandbox directory and runs the preflight check. Upgrade (an .env already exists in --dir): loads the new
# images and replaces the release files; .env is kept and only CODEPILOT_VERSION is updated. Take a backup
# first (make backup) and start the new version with `docker compose up -d`.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
DIR=/opt/codepilot
EXEC_DIR=/srv/codepilot/execution
LOAD=1
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="$2"; shift 2 ;;
    --execution-dir) EXEC_DIR="$2"; shift 2 ;;
    --skip-load) LOAD=0; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

step() { echo; echo "==> $*"; }
fail() { echo "ERROR: $*" >&2; exit 1; }
secret() { head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'; }
set_env() {  # set_env KEY VALUE: replace the line, or append it
  if grep -q "^$1=" "$DIR/.env"; then
    sed -i "s|^$1=.*|$1=$2|" "$DIR/.env"
  else
    echo "$1=$2" >> "$DIR/.env"
  fi
}

step "Checking the bundle"
(cd "$HERE" && sha256sum --check --quiet SHA256SUMS) || fail "checksum mismatch: the bundle is incomplete or corrupted"
VERSION=$(tr -d '[:space:]' < "$HERE/VERSION")
echo "CodePilot Enterprise $VERSION"

step "Checking Docker"
command -v docker >/dev/null || fail "Docker is not installed. Install Docker Engine and the compose plugin from your internal package repository."
docker info >/dev/null 2>&1 || fail "cannot reach the Docker daemon (run with sudo, or as a member of the docker group)"
docker compose version >/dev/null 2>&1 || fail "the Docker compose plugin (v2) is missing"
ARCH=$(uname -m)
[ "$ARCH" = x86_64 ] || echo "WARNING: this host is $ARCH; the bundle images are x86_64 unless it was built on $ARCH"

if [ "$LOAD" = 1 ]; then
  step "Loading $(wc -l < "$HERE/images.txt") images (this takes several minutes)"
  gunzip -c "$HERE/images.tar.gz" | docker load
fi
while read -r img; do
  docker image inspect "$img" >/dev/null 2>&1 || fail "image missing after loading: $img"
done < "$HERE/images.txt"

UPGRADE=0
[ -f "$DIR/.env" ] && UPGRADE=1
if [ "$UPGRADE" = 1 ]; then
  step "Upgrading the installation in $DIR (.env is kept)"
else
  step "Installing into $DIR"
fi
mkdir -p "$DIR"
tar -xzf "$HERE/source.tar.gz" -C "$DIR" --strip-components=1

if [ "$UPGRADE" = 0 ]; then
  cp "$DIR/.env.example" "$DIR/.env"
  chmod 600 "$DIR/.env"
  for k in ENCRYPTION_KEY SESSION_SECRET POSTGRES_PASSWORD GRAFANA_ADMIN_PASSWORD; do
    set_env "$k" "$(secret)"
  done
  set_env EXECUTION_DATA_HOST_DIR "$EXEC_DIR"
  echo "Created $DIR/.env with generated ENCRYPTION_KEY, SESSION_SECRET, POSTGRES_PASSWORD, GRAFANA_ADMIN_PASSWORD."
fi
set_env CODEPILOT_VERSION "$VERSION"
grep -q "^COMPOSE_FILE=" "$DIR/.env" || set_env COMPOSE_FILE "docker-compose.yml:docker-compose.offline.yml"

EXEC_DIR=$(grep -E '^EXECUTION_DATA_HOST_DIR=' "$DIR/.env" | tail -1 | cut -d= -f2-)
mkdir -p "$EXEC_DIR"
chown 1000:1000 "$EXEC_DIR" 2>/dev/null \
  || echo "WARNING: could not give $EXEC_DIR to UID 1000 (run install.sh with sudo, or: sudo chown 1000:1000 $EXEC_DIR)"
if [ -n "${SUDO_USER:-}" ]; then
  chown -R "$SUDO_USER" "$DIR"   # so make and docker compose work without root afterwards
fi

step "Preflight"
(cd "$DIR" && scripts/offline/preflight.sh) || true

echo
if [ "$UPGRADE" = 1 ]; then
  cat <<EOF
Next steps:
  cd $DIR
  make backup                 # if you have not taken one yet
  docker compose up -d        # migrations run automatically
  make monitoring             # if you use the monitoring stack
EOF
else
  cat <<EOF
Next steps:
  1. Edit $DIR/.env: APP_URL (the address users open), ADMIN_PASSWORD (12+ characters),
     and APP_ENV/COOKIE_SECURE for HTTP or HTTPS (README.md, section 4).
  2. Back up ENCRYPTION_KEY: without it, stored GitLab tokens and API keys cannot be decrypted.
  3. cd $DIR && scripts/offline/preflight.sh && docker compose up -d
  4. Sign in as the administrator, connect your internal GitLab and LLM, and set Package sources to your
     internal mirror (README.md, section 6).
EOF
fi
