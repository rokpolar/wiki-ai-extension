#!/usr/bin/env bash
# Readiness fails closed for every required service; wiki-only deliberately excludes AI.
set -euo pipefail
OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${OPS_DIR}/common.sh"
require_container() {
  [[ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" == true ]] || { echo "Required service unavailable: $1" >&2; return 1; }
}
probe() { curl -fsS --max-time 10 "$1" >/dev/null; }
ready_probe() {
  curl -fsS --max-time 10 "$1" | python3 -c 'import json,sys; data=json.load(sys.stdin); sys.exit(0 if data.get("ready") is True else 1)'
}
opensearch_probe() {
  if [[ -n "${LOCAL_OPENSEARCH_URL:-}" ]]; then
    curl -fsS --max-time 10 "${LOCAL_OPENSEARCH_URL}"
  else
    # The production OpenSearch port is not published on the host.
    docker exec opensearch curl -fsS --max-time 10 http://127.0.0.1:9200/_cluster/health
  fi | python3 -c 'import json,sys; data=json.load(sys.stdin); sys.exit(0 if isinstance(data,dict) and data.get("status") in {"green","yellow"} and data.get("timed_out") is False else 1)'
}
for name in mariadb opensearch sffwiki; do require_container "${name}"; done
probe "${PUBLIC_WIKI_URL:-https://sffwiki.org/}"
opensearch_probe
if [[ "${SFFWIKI_PROFILE}" == full ]]; then
  require_container ai_extension_redis
  require_container ai_extension_api
  require_container ai_extension_plugin
  require_container ai_extension_source_worker
  require_container filter_extension_redis
  require_container filter_extension_api
  ready_probe "${LOCAL_AI_EXTENSION_URL:-http://127.0.0.1:49215/readyz}"
  ready_probe "${LOCAL_PLUGIN_URL:-http://127.0.0.1:49218/readyz}"
  ready_probe "${LOCAL_FILTER_URL:-http://127.0.0.1:49216/readyz}"
  if [[ "${AUTO_APPROVAL_ENABLED}" == true ]]; then
    require_container ai_extension_registration_worker
    require_container ai_extension_beat
  fi
fi
logger -t sffwiki-health "ready profile=${SFFWIKI_PROFILE}"
