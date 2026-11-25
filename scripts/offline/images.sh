#!/usr/bin/env bash
# Prints every image a CodePilot deployment needs, one per line: application, sandbox and third-party images
# (monitoring included). Used by the offline bundle, the preflight check, `make save-images` and release.sh.
#
#   scripts/offline/images.sh            # all images
#   scripts/offline/images.sh --external # third-party images only (the ones `docker pull` fetches)
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=${CODEPILOT_VERSION:-$(tr -d '[:space:]' < VERSION)}
PREFIX=${CODEPILOT_IMAGE_PREFIX:-codepilot}

if [ "${1:-}" != "--external" ]; then
  echo "$PREFIX/backend:$VERSION"
  echo "$PREFIX/web:$VERSION"
  for lang in python node dotnet java; do
    echo "$PREFIX/sandbox-$lang:1.0"
  done
fi
grep -Ev '^[[:space:]]*(#|$)' infrastructure/offline/images.txt
