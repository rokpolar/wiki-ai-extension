#!/usr/bin/env bash
# Lightweight health probes for wiki stack.
set -euo pipefail

LOG_TAG="sffwiki-health"
PUBLIC_WIKI="${PUBLIC_WIKI_URL:-https://sffwiki.org/}"
LOCAL_OPENSEARCH="${LOCAL_OPENSEARCH_URL:-http://127.0.0.1:9200/_cluster/health}"

curl -fsS --max-time 15 "${PUBLIC_WIKI}" >/dev/null

if curl -fsS --max-time 5 "${LOCAL_OPENSEARCH}" >/dev/null 2>&1; then
  :
elif command -v docker >/dev/null 2>&1 && docker inspect -f '{{.State.Running}}' opensearch 2>/dev/null | grep -q true; then
  docker exec opensearch curl -fsS --max-time 5 http://127.0.0.1:9200/_cluster/health >/dev/null
fi

logger -t "${LOG_TAG}" "ok wiki opensearch"
