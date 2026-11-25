#!/usr/bin/env bash
# Checks a CodePilot installation before (re)starting it, online or air-gapped:
#   - .env: required secrets present and strong enough, URL and cookie settings consistent
#   - every image the deployment needs is present locally (nothing will be pulled)
#   - docker compose configuration is valid
#   - sandbox directory exists and belongs to UID 1000; free disk space
#   - the backend image works without network (tree-sitter grammars baked in)
#
#   scripts/offline/preflight.sh        exit code 1 when a problem would stop CodePilot from working
set -uo pipefail
cd "$(dirname "$0")/../.."

ERRORS=0
WARNINGS=0
ok()   { echo "  ok    $*"; }
warn() { echo "  WARN  $*"; WARNINGS=$((WARNINGS + 1)); }
err()  { echo "  FAIL  $*"; ERRORS=$((ERRORS + 1)); }
val()  { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }

echo "Configuration (.env)"
if [ ! -f .env ]; then
  err ".env is missing (cp .env.example .env, then follow docs/DEPLOYMENT.md section 4)"
  echo; echo "1 problem found."; exit 1
fi
for k in ENCRYPTION_KEY POSTGRES_PASSWORD; do
  if [ -n "$(val "$k")" ]; then ok "$k is set"; else err "$k is empty"; fi
done
S=$(val SESSION_SECRET)
if [ "${#S}" -ge 32 ]; then ok "SESSION_SECRET is set"; else err "SESSION_SECRET must be at least 32 characters"; fi
A=$(val ADMIN_PASSWORD)
if [ -z "$A" ]; then
  warn "ADMIN_PASSWORD is empty: no local administrator will be created (needed for the first sign-in)"
elif [ "${#A}" -lt 12 ]; then
  err "ADMIN_PASSWORD must be at least 12 characters"
else
  ok "ADMIN_PASSWORD is set"
fi
URL=$(val APP_URL)
ENVNAME=$(val APP_ENV)
SECURE=$(val COOKIE_SECURE)
case "$URL" in
  ""|*corp.example*) err "APP_URL is not set to the address users open" ;;
  https://*) ok "APP_URL=$URL" ;;
  http://*)
    if [ "$ENVNAME" = production ]; then
      err "APP_URL is http:// but APP_ENV=production requires HTTPS (or use the HTTP trial settings)"
    else
      ok "APP_URL=$URL (HTTP trial)"
    fi ;;
  *) err "APP_URL must start with http:// or https://" ;;
esac
if [ "$ENVNAME" = production ] && [ "$SECURE" != true ]; then
  err "APP_ENV=production requires COOKIE_SECURE=true"
fi

echo "Images"
export CODEPILOT_VERSION="${CODEPILOT_VERSION:-$(val CODEPILOT_VERSION)}"
export CODEPILOT_IMAGE_PREFIX="${CODEPILOT_IMAGE_PREFIX:-$(val CODEPILOT_IMAGE_PREFIX)}"
[ -n "$CODEPILOT_VERSION" ] || CODEPILOT_VERSION=$(tr -d '[:space:]' < VERSION)
[ -n "$CODEPILOT_IMAGE_PREFIX" ] || CODEPILOT_IMAGE_PREFIX=codepilot
MISSING=0
while read -r img; do
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    case "$img" in
      prom/*|grafana/*) warn "monitoring image missing: $img (needed only for make monitoring)" ;;
      *) err "image missing: $img"; MISSING=1 ;;
    esac
  fi
done < <(scripts/offline/images.sh)
[ "$MISSING" = 0 ] && ok "application, sandbox and service images are present"

echo "Docker compose"
if docker compose config -q 2>/tmp/codepilot-compose-check.$$; then
  ok "configuration is valid (COMPOSE_FILE=${COMPOSE_FILE:-$(val COMPOSE_FILE)})"
else
  err "docker compose config failed: $(head -c 300 /tmp/codepilot-compose-check.$$)"
fi
rm -f /tmp/codepilot-compose-check.$$

echo "Host"
EXEC=$(val EXECUTION_DATA_HOST_DIR)
EXEC=${EXEC:-/srv/codepilot/execution}
if [ ! -d "$EXEC" ]; then
  err "sandbox directory $EXEC does not exist (sudo mkdir -p $EXEC && sudo chown 1000:1000 $EXEC)"
elif [ "$(stat -c %u "$EXEC")" != 1000 ]; then
  err "sandbox directory $EXEC must belong to UID 1000 (sudo chown 1000:1000 $EXEC)"
else
  ok "sandbox directory $EXEC"
  FREE_GB=$(( $(df -Pk "$EXEC" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
  if [ "$FREE_GB" -lt 10 ]; then warn "only ${FREE_GB} GB free for sandbox runs and the dependency cache"; else ok "${FREE_GB} GB free for sandbox runs"; fi
fi
DOCKER_ROOT=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
if [ -d "$DOCKER_ROOT" ]; then
  FREE_GB=$(( $(df -Pk "$DOCKER_ROOT" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
  if [ "$FREE_GB" -lt 20 ]; then warn "only ${FREE_GB} GB free in $DOCKER_ROOT (images, database, volumes)"; else ok "${FREE_GB} GB free in $DOCKER_ROOT"; fi
fi

BACKEND="$CODEPILOT_IMAGE_PREFIX/backend:$CODEPILOT_VERSION"
if docker image inspect "$BACKEND" >/dev/null 2>&1; then
  if docker run --rm --network none "$BACKEND" python -m app.modules.repository_intelligence.grammars check >/dev/null 2>&1; then
    ok "backend image works offline (code-intelligence grammars included)"
  else
    warn "backend image lacks the tree-sitter grammars (rebuild it: docker compose build); symbol extraction is off"
  fi
fi

echo
if [ "$ERRORS" -gt 0 ]; then
  echo "$ERRORS problem(s), $WARNINGS warning(s). Fix the problems before docker compose up -d."
  exit 1
fi
echo "Ready ($WARNINGS warning(s)): docker compose up -d"
