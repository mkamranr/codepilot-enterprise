#!/usr/bin/env bash
# Build the release package: a source tarball containing everything needed to build and run CodePilot on a
# server (compose file, infrastructure configuration, scripts, docs), plus checksums. Optionally the built images.
#
#   scripts/ops/release.sh [--images] [--out dist]
#
# Run from a clean checkout of the release commit; refuses to package uncommitted changes unless --allow-dirty.
set -euo pipefail

OUT=dist
WITH_IMAGES=0
ALLOW_DIRTY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --images) WITH_IMAGES=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/../.."
VERSION=$(tr -d '[:space:]' < VERSION)
PREFIX=${CODEPILOT_IMAGE_PREFIX:-codepilot}
if [ "$ALLOW_DIRTY" != 1 ] && [ -n "$(git status --porcelain)" ]; then
  echo "working tree has uncommitted changes (use --allow-dirty to package anyway)" >&2
  exit 1
fi
grep -q "^## \[$VERSION\]" CHANGELOG.md || { echo "CHANGELOG.md has no entry for $VERSION" >&2; exit 1; }

mkdir -p "$OUT"
NAME="codepilot-enterprise-$VERSION"
git archive --format=tar.gz --prefix="$NAME/" -o "$OUT/$NAME.tar.gz" HEAD
echo "source: $OUT/$NAME.tar.gz"

if [ "$WITH_IMAGES" = 1 ]; then
  CODEPILOT_VERSION=$VERSION docker compose build
  for lang in python node dotnet java; do
    docker build -t "$PREFIX/sandbox-$lang:1.0" "infrastructure/docker/sandbox/$lang"
  done
  docker compose pull postgres redis qdrant docker-proxy
  docker save "$PREFIX/backend:$VERSION" "$PREFIX/web:$VERSION" \
    "$PREFIX/sandbox-python:1.0" "$PREFIX/sandbox-node:1.0" "$PREFIX/sandbox-dotnet:1.0" "$PREFIX/sandbox-java:1.0" \
    postgres:16-alpine redis:7-alpine qdrant/qdrant:v1.12.4 tecnativa/docker-socket-proxy:0.3 \
    | gzip > "$OUT/$NAME-images.tar.gz"
  echo "images: $OUT/$NAME-images.tar.gz"
fi

(cd "$OUT" && sha256sum "$NAME"*.tar.gz > "$NAME.SHA256SUMS")
echo "checksums: $OUT/$NAME.SHA256SUMS"
