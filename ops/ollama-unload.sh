#!/usr/bin/env bash
# Unload all Ollama models from RAM (free memory for wiki caches).
set -euo pipefail

OLLAMA_HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"

mapfile -t loaded < <(curl -fsS "${OLLAMA_HOST}/api/ps" 2>/dev/null | python3 -c "
import json,sys
for m in json.load(sys.stdin).get('models', []):
    print(m['name'])
" 2>/dev/null || true)

for name in "${loaded[@]}"; do
  curl -fsS --max-time 30 "${OLLAMA_HOST}/api/generate" \
    -d "{\"model\":\"${name}\",\"keep_alive\":0,\"stream\":false}" >/dev/null || true
done

logger -t ollama-warm "unloaded all models"
