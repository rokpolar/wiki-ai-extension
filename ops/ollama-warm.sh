#!/usr/bin/env bash
# Keep one Ollama model loaded in RAM (unload others first).
set -euo pipefail

MODEL="${OLLAMA_WARM_MODEL:-gemma4:12b}"
OLLAMA_HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"

mapfile -t loaded < <(curl -fsS "${OLLAMA_HOST}/api/ps" | python3 -c "
import json,sys
for m in json.load(sys.stdin).get('models', []):
    print(m['name'])
" 2>/dev/null || true)

for name in "${loaded[@]}"; do
  [[ "${name}" == "${MODEL}" ]] && continue
  curl -fsS --max-time 30 "${OLLAMA_HOST}/api/generate" \
    -d "{\"model\":\"${name}\",\"keep_alive\":0,\"stream\":false}" >/dev/null || true
done

curl -fsS --max-time 300 "${OLLAMA_HOST}/api/generate" \
  -d "{\"model\":\"${MODEL}\",\"prompt\":\"ready\",\"keep_alive\":-1,\"stream\":false}" >/dev/null

logger -t ollama-warm "loaded ${MODEL}"
