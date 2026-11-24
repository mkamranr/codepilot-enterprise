#!/usr/bin/env bash
# Restore a backup made by scripts/ops/backup.sh.
#
#   scripts/ops/restore.sh <backup-dir> [--yes]        replace the live database with the backup
#   scripts/ops/restore.sh <backup-dir> --verify        restore into a scratch database, check it, drop it
#
# The live restore stops the application, recreates the database, restores, runs migrations (a backup from an
# older release is upgraded), restarts and waits for /health/ready. ENCRYPTION_KEY in .env must be the key that
# was active when the backup was taken (or be listed in ENCRYPTION_KEYS_PREVIOUS) - compare with <backup-dir>/env.
set -euo pipefail

[ $# -ge 1 ] || { sed -n '2,10p' "$0"; exit 2; }
SRC=$(cd "$1" && pwd)
MODE=live
ASSUME_YES=0
shift
for a in "$@"; do
  case "$a" in
    --yes) ASSUME_YES=1 ;;
    --verify) MODE=verify ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/../.."
compose() { docker compose "$@"; }
log() { echo "[$(date '+%F %T')] $*"; }
psql_admin() { compose exec -T postgres sh -c "psql -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d postgres -Atc \"$1\""; }

[ -f "$SRC/postgres.dump" ] || { echo "$SRC/postgres.dump not found" >&2; exit 1; }
log "checking checksums"
(cd "$SRC" && sha256sum --quiet -c SHA256SUMS)

compose up -d postgres
for _ in $(seq 1 60); do compose exec -T postgres sh -c 'pg_isready -U "$POSTGRES_USER"' >/dev/null 2>&1 && break; sleep 2; done

if [ "$MODE" = verify ]; then
  DB=codepilot_restore_verify
  log "restoring into scratch database $DB"
  psql_admin "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null
  psql_admin "CREATE DATABASE $DB" >/dev/null
  compose exec -T postgres sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $DB --no-owner --no-privileges --exit-on-error" < "$SRC/postgres.dump"
  compose exec -T postgres sh -c "psql -U \"\$POSTGRES_USER\" -d $DB -At -F ' ' -c \"
    select 'alembic_version', version_num from alembic_version
    union all select 'organizations', count(*)::text from organizations
    union all select 'users', count(*)::text from users
    union all select 'engineering_tasks', count(*)::text from engineering_tasks
    union all select 'audit_logs', count(*)::text from audit_logs\""
  psql_admin "DROP DATABASE $DB WITH (FORCE)" >/dev/null
  log "verify OK: the backup restores cleanly"
  exit 0
fi

if [ "$ASSUME_YES" != 1 ]; then
  echo "This REPLACES the live CodePilot database with $SRC (taken $(grep -o '"created_at": "[^"]*"' "$SRC/manifest.json" 2>/dev/null | cut -d'"' -f4))."
  read -r -p "Type 'restore' to continue: " answer
  [ "$answer" = restore ] || { echo "aborted"; exit 1; }
fi
if [ -f "$SRC/env" ] && [ -f .env ]; then
  if [ "$(grep '^ENCRYPTION_KEY=' "$SRC/env")" != "$(grep '^ENCRYPTION_KEY=' .env)" ]; then
    echo "WARNING: ENCRYPTION_KEY differs from the backup. Stored secrets stay readable only if the backup's key is"
    echo "         in ENCRYPTION_KEYS_PREVIOUS. Otherwise re-enter GitLab/provider secrets after the restore."
  fi
fi

log "stopping application services"
compose stop nginx backend worker scheduler sandbox-worker >/dev/null 2>&1 || true
log "recreating database"
DB_NAME=$(compose exec -T postgres sh -c 'echo "$POSTGRES_DB"' | tr -d '\r')
psql_admin "DROP DATABASE IF EXISTS \\\"$DB_NAME\\\" WITH (FORCE)" >/dev/null
psql_admin "CREATE DATABASE \\\"$DB_NAME\\\"" >/dev/null
log "restoring"
compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error' < "$SRC/postgres.dump"
log "applying migrations"
compose run --rm migrate
if [ -f "$SRC/qdrant.snapshot" ]; then
  log "Qdrant snapshot present: to restore it, see docs/OPERATIONS.md (or simply re-index from Code Intelligence)"
fi
log "starting application"
compose up -d
for _ in $(seq 1 60); do
  if compose exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)" >/dev/null 2>&1; then
    log "restore complete; application is ready"
    exit 0
  fi
  sleep 3
done
echo "application did not become ready; check: docker compose logs backend" >&2
exit 1
