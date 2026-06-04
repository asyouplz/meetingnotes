#!/usr/bin/env bash

set -euo pipefail

SINCE_VALUE="${1:-${SINCE:-30d}}"
LIMIT_VALUE="${2:-${LIMIT:-200}}"
JOB_NAME="${3:-manual}"
LOG_PATH="${LOG_PATH:-/logs/tiro-sqlite-export.log}"
LOCK_PATH="${LOCK_PATH:-/state/tiro-sqlite-export.lock}"
DB_PATH="${TIRO_DB_PATH:-/meetingnote/tiro.sqlite3}"
HOSTNAME="${TIRO_HOSTNAME:-https://api.tiro.ooo}"

mkdir -p "$(dirname "$LOG_PATH")" "$(dirname "$LOCK_PATH")"

ts() {
  date -Iseconds
}

{
  echo "=== $(ts) requested job=${JOB_NAME} since=${SINCE_VALUE} limit=${LIMIT_VALUE} ==="
  flock -n "$LOCK_PATH" python3 /app/scripts/export-tiro-to-sqlite.py \
    --db-path "$DB_PATH" \
    --hostname "$HOSTNAME" \
    --since "$SINCE_VALUE" \
    --limit "$LIMIT_VALUE"
  status=$?
  echo "=== $(ts) finished job=${JOB_NAME} status=${status} ==="
  exit "$status"
} >> "$LOG_PATH" 2>&1
