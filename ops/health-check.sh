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
for name in mariadb opensearch sffwiki; do require_container "${name}"; done
probe "${PUBLIC_WIKI_URL:-https://sffwiki.org/}"
probe "${LOCAL_OPENSEARCH_URL:-http://127.0.0.1:9200/_cluster/health}"
if [[ "${SFFWIKI_PROFILE}" == full ]]; then
  require_container ai_extension_redis
  require_container ai_extension_api
  require_container ai_extension_plugin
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
