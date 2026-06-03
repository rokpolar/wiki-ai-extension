#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARBALL="${1:-}"
FRONTEND="${REPO_ROOT}/frontend"
BUILD="${REPO_ROOT}/ai_extension_build"
STATIC="${REPO_ROOT}/backend/static"
BASE_PATH="/ai-extension"

log() { echo "[deploy-ai-extension-ui] $*"; }

if [[ -n "$TARBALL" && -f "$TARBALL" ]]; then
  log "Extracting $TARBALL ..."
  rm -rf "$FRONTEND"
  tar -xzf "$TARBALL" -C "$REPO_ROOT"
  FRONTEND="${REPO_ROOT}/frontend"
fi

if [[ ! -f "$FRONTEND/package.json" ]]; then
  log "ERROR: $FRONTEND/package.json not found"
  exit 1
fi

log "Building Svelte UI (base=${BASE_PATH}) ..."
if grep -q '__AI_EXTENSION_BASE__' "$FRONTEND/vite.config.js" 2>/dev/null; then
  cp "$FRONTEND/vite.config.js" "$FRONTEND/vite.config.js.bak"
  sed "s|__AI_EXTENSION_BASE__|${BASE_PATH#/}|g" "$FRONTEND/vite.config.js.bak" > "$FRONTEND/vite.config.js"
elif ! grep -q "\"${BASE_PATH}/static/ai-extension-ui/\"" "$FRONTEND/vite.config.js" 2>/dev/null; then
  log "WARN: vite.config.js base path looks unexpected; check $FRONTEND/vite.config.js"
fi

mkdir -p "$BUILD"
sudo docker run --rm \
  -v "$FRONTEND:/app" \
  -v "$BUILD:/out" \
  -w /app \
  node:22-bookworm \
  bash -lc 'rm -rf node_modules && npm ci && npm run build && node scripts/verify-ui-chrome.js && cp -a ../ai_extension_build/. /out/'

log "Deploying to FastAPI static ..."
mkdir -p "$STATIC/ai-extension-ui"
cp -f "$BUILD"/*.html "$STATIC/"
cp -rf "$BUILD/assets" "$STATIC/ai-extension-ui/"

log "Done. UI: https://sffwiki.org/ai-extension/"
