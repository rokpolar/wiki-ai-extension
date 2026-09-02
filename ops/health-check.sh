#!/usr/bin/env bash
# Lightweight health probes for wiki stack.
set -euo pipefail

LOG_TAG="sffwiki-health"
PUBLIC_WIKI="${PUBLIC_WIKI_URL:-https://sffwiki.org/}"
LOCAL_OPENSEARCH="${LOCAL_OPENSEARCH_URL:-http://127.0.0.1:9200/_cluster/health}"
LOCAL_AI_EXTENSION="${LOCAL_AI_EXTENSION_URL:-http://127.0.0.1:49215/health}"

curl -fsS --max-time 15 "${PUBLIC_WIKI}" >/dev/null

if curl -fsS --max-time 5 "${LOCAL_OPENSEARCH}" >/dev/null 2>&1; then
  :
elif command -v docker >/dev/null 2>&1 && docker inspect -f '{{.State.Running}}' opensearch 2>/dev/null | grep -q true; then
  docker exec opensearch curl -fsS --max-time 5 http://127.0.0.1:9200/_cluster/health >/dev/null
fi

if curl -fsS --max-time 5 "${LOCAL_AI_EXTENSION}" >/dev/null 2>&1; then
  :
elif command -v docker >/dev/null 2>&1 && docker inspect -f '{{.State.Running}}' ai_extension_api 2>/dev/null | grep -q true; then
  docker exec ai_extension_api curl -fsS --max-time 5 http://127.0.0.1:8000/health >/dev/null
fi

if command -v docker >/dev/null 2>&1; then
  for svc in ai_extension_bot_worker ai_extension_registration_worker ai_extension_beat; do
    if docker inspect "${svc}" >/dev/null 2>&1; then
      test "$(docker inspect -f '{{.State.Running}}' "${svc}")" = "true"
    fi
  done
  if [ "${AUTO_APPROVAL_ENABLED:-false}" = "true" ]; then
    test "$(docker inspect -f '{{.State.Running}}' ai_extension_registration_worker 2>/dev/null)" = "true"
  fi
fi

logger -t "${LOG_TAG}" "ok wiki opensearch ai-extension workers"
