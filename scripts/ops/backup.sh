#!/usr/bin/env bash
# CodePilot backup: PostgreSQL (all application data, LangGraph checkpoints, audit log, encrypted secrets),
# optionally a Qdrant snapshot, and a copy of .env (holds ENCRYPTION_KEY - without it stored secrets are lost).
#
#   scripts/ops/backup.sh [--dir /var/backups/codepilot] [--keep 14] [--with-qdrant] [--no-env]
#
# Run from anywhere on the Docker host; the stack must be running. Schedule with cron, e.g.
#   15 2 * * *  /opt/codepilot/scripts/ops/backup.sh --dir /var/backups/codepilot --keep 14 >> /var/log/codepilot-backup.log 2>&1
# Repository clones and sandbox workspaces are disposable and not backed up. Qdrant can be rebuilt by re-indexing,
# so --with-qdrant is only a time saver.
set -euo pipefail

DIR=/var/backups/codepilot
KEEP=14
WITH_QDRANT=0
WITH_ENV=1
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="$2"; shift 2 ;;
    --keep) KEEP="$2"; shift 2 ;;
    --with-qdrant) WITH_QDRANT=1; shift ;;
    --no-env) WITH_ENV=0; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/../.."
compose() { docker compose "$@"; }
log() { echo "[$(date '+%F %T')] $*"; }

compose ps --status running --services | grep -qx postgres || { echo "postgres is not running (docker compose up -d)" >&2; exit 1; }

STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$DIR/codepilot-$STAMP"
mkdir -p "$OUT"
chmod 700 "$OUT"
trap 'rc=$?; if [ $rc -ne 0 ]; then log "backup FAILED, removing $OUT"; rm -rf "$OUT"; fi' EXIT

log "dumping PostgreSQL"
# Custom format (-Fc): compressed, restorable with pg_restore, tolerant of a newer server version.
compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-privileges' \
  > "$OUT/postgres.dump"
# A dump that pg_restore cannot list is useless: fail now rather than on restore day.
compose exec -T postgres pg_restore --list < "$OUT/postgres.dump" > "$OUT/postgres.toc"
compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select version_num from alembic_version"' \
  > "$OUT/alembic_version"

if [ "$WITH_QDRANT" = 1 ]; then
  log "creating Qdrant snapshot"
  compose exec -T backend python - > "$OUT/qdrant.snapshot" <<'PY'
import json, os, sys, urllib.request
base = os.environ.get("QDRANT_URL", "http://qdrant:6333").rstrip("/")
name = json.load(urllib.request.urlopen(urllib.request.Request(base + "/snapshots", method="POST"), timeout=600))["result"]["name"]
with urllib.request.urlopen(f"{base}/snapshots/{name}", timeout=600) as r:
    while chunk := r.read(1 << 20):
        sys.stdout.buffer.write(chunk)
urllib.request.urlopen(urllib.request.Request(f"{base}/snapshots/{name}", method="DELETE"), timeout=60)
PY
fi

if [ "$WITH_ENV" = 1 ] && [ -f .env ]; then
  cp .env "$OUT/env"
  chmod 600 "$OUT/env"
fi

VERSION=$(cat VERSION 2>/dev/null || echo unknown)
cat > "$OUT/manifest.json" <<JSON
{"application": "codepilot-enterprise", "version": "$VERSION", "created_at": "$(date -u +%FT%TZ)",
 "alembic_version": "$(tr -d '[:space:]' < "$OUT/alembic_version")", "qdrant_snapshot": $([ "$WITH_QDRANT" = 1 ] && echo true || echo false),
 "env_included": $([ -f "$OUT/env" ] && echo true || echo false)}
JSON
(cd "$OUT" && sha256sum -- * > SHA256SUMS)
log "backup written to $OUT ($(du -sh "$OUT" | cut -f1))"

if [ "$KEEP" -gt 0 ]; then
  ls -1d "$DIR"/codepilot-* 2>/dev/null | sort | head -n -"$KEEP" | while read -r old; do
    log "pruning $old"; rm -rf "$old"
  done
fi
