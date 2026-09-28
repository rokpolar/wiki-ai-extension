#!/usr/bin/env bash
# Crawl/refurb-extension Redis 상품 캐시를 갱신한다.
set -euo pipefail

API_URL="${REFURB_API_URL:-http://127.0.0.1:49217}"
TIMEOUT="${REFURB_REFRESH_TIMEOUT:-600}"

log() { echo "[refurb-refresh] $*"; }

if ! curl -fsS --max-time 5 "${API_URL}/api/health" >/dev/null; then
  log "refurb API not ready at ${API_URL}"
  exit 1
fi

log "Refreshing refurb mall indexes"
result=$(curl -fsS --max-time "${TIMEOUT}" -X POST "${API_URL}/api/refresh")
ok=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("ok", 0))' <<<"${result}")
total=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("total", 0))' <<<"${result}")
failed=$(python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("failed", [])))' <<<"${result}")
skipped=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("skipped", False))' <<<"${result}")

log "Refreshed ${ok}/${total} sources (${failed} failed, skipped=${skipped})"
logger -t refurb-refresh "refreshed ${ok}/${total} refurb sources (${failed} failed, skipped=${skipped})"
