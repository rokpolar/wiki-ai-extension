#!/usr/bin/env bash
# Remove artificial Redis warm keys from utilization experiments.
set -euo pipefail

CONTAINER="${REDIS_CONTAINER:-ai_extension_redis}"

docker exec "${CONTAINER}" sh -c '
keys=$(redis-cli --scan --pattern "sffwiki:warm:*" | wc -l)
if [ "$keys" -gt 0 ]; then
  redis-cli --scan --pattern "sffwiki:warm:*" | xargs -r -n 500 redis-cli DEL
fi
redis-cli INFO memory | grep used_memory_human
'

logger -t redis-cleanup "removed sffwiki:warm:* keys"
