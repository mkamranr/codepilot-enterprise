#!/usr/bin/env bash
# Build the offline (air-gapped) installation bundle on an internet-connected machine with Docker.
#
#   scripts/offline/build-bundle.sh [--out dist] [--no-build] [--allow-dirty]
#
# Result: dist/codepilot-enterprise-<version>-offline.tar (+ .sha256) containing
#   images.tar.gz   every image (application, sandboxes, PostgreSQL, Redis, Qdrant, socket proxy, monitoring)
#   source.tar.gz   the release source (compose files, configuration, scripts, docs)
#   install.sh      installer for the target host (no internet needed)
#   README.md       docs/OFFLINE_INSTALL.md
#   images.txt, image-ids.txt, VERSION, SHA256SUMS
#
# Images are built for this machine's CPU architecture; build on the same architecture as the target (x86_64).
set -euo pipefail

OUT=dist
BUILD=1
ALLOW_DIRTY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --no-build) BUILD=0; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/../.."
VERSION=$(tr -d '[:space:]' < VERSION)
PREFIX=${CODEPILOT_IMAGE_PREFIX:-codepilot}
NAME="codepilot-enterprise-$VERSION-offline"
STAGE="$OUT/$NAME"
log() { echo "[$(date '+%F %T')] $*"; }

if [ "$ALLOW_DIRTY" != 1 ] && [ -n "$(git status --porcelain)" ]; then
  echo "working tree has uncommitted changes (commit them, or use --allow-dirty)" >&2
  exit 1
fi
grep -q "^## \[$VERSION\]" CHANGELOG.md || { echo "CHANGELOG.md has no entry for $VERSION" >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "docker with the compose plugin is required" >&2; exit 1; }

# docker compose needs a .env to load the project; use a throwaway copy on a build machine without one.
CREATED_ENV=0
if [ ! -f .env ]; then cp .env.example .env; CREATED_ENV=1; fi
cleanup() { if [ "$CREATED_ENV" = 1 ]; then rm -f .env; fi; }
trap cleanup EXIT
export CODEPILOT_VERSION="$VERSION" CODEPILOT_IMAGE_PREFIX="$PREFIX" POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-bundle-build}"
# The bundle must contain exactly the files of the release commit, not local edits of the compose file.
export COMPOSE_FILE=docker-compose.yml

if [ "$BUILD" = 1 ]; then
  log "building application images ($PREFIX/*:$VERSION)"
  docker compose build backend nginx
  for lang in python node dotnet java; do
    log "building sandbox image $PREFIX/sandbox-$lang:1.0"
    docker build -t "$PREFIX/sandbox-$lang:1.0" "infrastructure/docker/sandbox/$lang"
  done
fi

mapfile -t IMAGES < <(scripts/offline/images.sh)
while read -r img; do
  log "pulling $img"
  docker pull --quiet "$img" >/dev/null
done < <(scripts/offline/images.sh --external)
for img in "${IMAGES[@]}"; do
  docker image inspect "$img" >/dev/null 2>&1 || { echo "image not available: $img (build or pull it first)" >&2; exit 1; }
done

rm -rf "$STAGE"
mkdir -p "$STAGE"
log "verifying that the backend image works offline (tree-sitter grammars baked in)"
docker run --rm --network none "$PREFIX/backend:$VERSION" python -m app.modules.repository_intelligence.grammars check

log "saving ${#IMAGES[@]} images (this takes a while)"
docker save "${IMAGES[@]}" | gzip > "$STAGE/images.tar.gz"
printf '%s\n' "${IMAGES[@]}" > "$STAGE/images.txt"
for img in "${IMAGES[@]}"; do
  echo "$(docker image inspect --format '{{.Id}}' "$img") $img"
done > "$STAGE/image-ids.txt"

log "packaging source"
git archive --format=tar.gz --prefix="codepilot-enterprise-$VERSION/" -o "$STAGE/source.tar.gz" HEAD
cp scripts/offline/install.sh "$STAGE/install.sh"
chmod +x "$STAGE/install.sh"
cp docs/OFFLINE_INSTALL.md "$STAGE/README.md"
echo "$VERSION" > "$STAGE/VERSION"
(cd "$STAGE" && sha256sum images.tar.gz source.tar.gz install.sh README.md images.txt image-ids.txt VERSION > SHA256SUMS)

tar -C "$OUT" -cf "$OUT/$NAME.tar" "$NAME"
(cd "$OUT" && sha256sum "$NAME.tar" > "$NAME.tar.sha256")
rm -rf "$STAGE"
log "bundle: $OUT/$NAME.tar ($(du -h "$OUT/$NAME.tar" | cut -f1)), checksum: $OUT/$NAME.tar.sha256"
log "transfer both files to the target host, then: tar -xf $NAME.tar && sudo $NAME/install.sh"
