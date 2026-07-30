#!/usr/bin/env bash
# Pre-warm filter-extension Redis caches (groups + each part group index).
set -euo pipefail

API_URL="${FILTER_API_URL:-http://127.0.0.1:49216}"
TIMEOUT="${FILTER_WARM_TIMEOUT:-120}"

log() { echo "[filter-warm] $*"; }

if ! curl -fsS --max-time 5 "${API_URL}/api/health" >/dev/null; then
  log "filter API not ready at ${API_URL}"
  exit 1
fi

log "Warming template group list"
groups_file=$(mktemp)
curl -fsS --max-time "${TIMEOUT}" "${API_URL}/api/templates" >"${groups_file}"

count=0
total=0
while IFS= read -r template; do
  [[ -z "${template}" ]] && continue
  total=$((total + 1))
  log "Warming group: ${template}"
  if curl -fsS --max-time "${TIMEOUT}" "${API_URL}/api/group/${template}" >/dev/null; then
    count=$((count + 1))
  else
    log "WARN: failed to warm ${template}"
  fi
done < <(python3 - "${groups_file}" <<'PY'
import json, sys, urllib.parse
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
for group in data.get("groups", []):
    name = group.get("name", "")
    if name:
        print(urllib.parse.quote(name, safe=""))
PY
)

rm -f "${groups_file}"
log "Warmed ${count}/${total} group indexes"
logger -t filter-warm "warmed ${count} filter group indexes"
