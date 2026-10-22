#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
sudo docker run --rm -v "${REPO_ROOT}:/workspace" -w /workspace/frontend node:22-bookworm \
  bash -lc 'npm ci && npm run check && npm test && npm run build'
echo "UI build ready: ${REPO_ROOT}/backend/static"
