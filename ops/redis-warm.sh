#!/usr/bin/env bash
# Pre-fill Redis up to ~900MB using stdin (-x) to avoid argv limits.
set -euo pipefail

CONTAINER="${REDIS_CONTAINER:-ai_extension_redis}"
TARGET_MB="${REDIS_WARM_MB:-900}"
KEYS=$((TARGET_MB * 4))

docker exec "${CONTAINER}" sh -c "
dd if=/dev/zero bs=1024 count=256 2>/dev/null | tr '\\0' 'A' > /tmp/redis-warm-chunk
i=0
while [ \"\$i\" -lt ${KEYS} ]; do
  cat /tmp/redis-warm-chunk | redis-cli -x SET \"sffwiki:warm:\$i\" >/dev/null
  i=\$((i + 1))
done
rm -f /tmp/redis-warm-chunk
redis-cli INFO memory | grep used_memory_human
"

logger -t redis-warm "prefilled redis (~${TARGET_MB}MB)"
