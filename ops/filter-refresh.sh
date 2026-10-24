#!/usr/bin/env bash
# Authenticated internal-only rebuild. Never put the token in argv or log output.
set -euo pipefail
umask 077
OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${OPS_DIR}/common.sh"
: "${FILTER_REFRESH_TOKEN:?Configure FILTER_REFRESH_TOKEN in protected operations.conf}"
API_URL="${FILTER_API_URL:-http://127.0.0.1:49216}"
TIMEOUT="${FILTER_REFRESH_TIMEOUT:-300}"
python3 - "${API_URL}" <<'PY'
import sys, urllib.parse
p=urllib.parse.urlsplit(sys.argv[1])
if p.scheme not in {'http','https'} or p.hostname not in {'127.0.0.1','localhost','::1'}:
    raise SystemExit('Refresh endpoint must use a loopback host')
PY
curl -fsS --max-time 5 "${API_URL}/readyz" >/dev/null
config="$(mktemp)"
trap 'rm -f "${config}"' EXIT
# Reject curl config control characters; token never appears in process arguments.
[[ "${FILTER_REFRESH_TOKEN}" != *$'\n'* && "${FILTER_REFRESH_TOKEN}" != *$'\r'* && "${FILTER_REFRESH_TOKEN}" != *'"'* && "${FILTER_REFRESH_TOKEN}" != *'\'* ]] || exit 1
printf 'header = "Authorization: Bearer %s"\n' "${FILTER_REFRESH_TOKEN}" > "${config}"
result="$(curl -fsS --config "${config}" --max-time "${TIMEOUT}" -X POST "${API_URL}/api/refresh")"
python3 -c 'import json,sys
r=json.load(sys.stdin); done=r.get("refreshed",0); total=r.get("total",0); failed=r.get("failed",[])
print(f"Refreshed {done}/{total} groups ({len(failed)} failed)")
raise SystemExit(0 if not failed and done == total else 1)' <<< "${result}"
logger -t filter-refresh 'filter refresh completed'
