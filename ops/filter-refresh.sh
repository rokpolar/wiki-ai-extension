#!/usr/bin/env bash
# Rebuild filter-extension Redis indexes (groups + every part group).
set -euo pipefail

API_URL="${FILTER_API_URL:-http://127.0.0.1:49216}"
TIMEOUT="${FILTER_REFRESH_TIMEOUT:-300}"

log() { echo "[filter-refresh] $*"; }

if ! curl -fsS --max-time 5 "${API_URL}/api/health" >/dev/null; then
  log "filter API not ready at ${API_URL}"
  exit 1
fi

log "Refreshing all filter group indexes"
result=$(curl -fsS --max-time "${TIMEOUT}" -X POST "${API_URL}/api/refresh")
refreshed=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("refreshed", 0))' <<<"${result}")
total=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("total", 0))' <<<"${result}")
failed=$(python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("failed", [])))' <<<"${result}")

log "Refreshed ${refreshed}/${total} groups (${failed} failed)"
logger -t filter-refresh "refreshed ${refreshed}/${total} filter group indexes (${failed} failed)"
