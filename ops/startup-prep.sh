#!/usr/bin/env bash
# Bring wiki + AI stacks back after instance boot.
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo $0"
  exit 1
fi

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/paths.sh"
WIKI_DIR="${SFFWIKI_DIR}"
AI_DIR="${AI_EXTENSION_DIR}"

log() { echo "[startup-prep] $*"; }

log "Waiting for Docker"
for _ in $(seq 1 30); do
  if docker info >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

log "Starting wiki stack"
cd "${WIKI_DIR}"
docker compose up -d mariadb opensearch
for _ in $(seq 1 30); do
  if docker exec mariadb mariadb-admin ping -u root --silent 2>/dev/null; then
    break
  fi
  sleep 2
done
docker compose up -d sffwiki

log "Starting AI Extension stack (optional; skipped by default)"
if [[ "${START_AI_EXTENSION:-0}" == "1" ]]; then
  cd "${AI_DIR}"
  docker compose up -d
fi

log "Warming MariaDB buffer pool"
"${OPS_DIR}/mariadb-warm.sh" || true

log "Waiting for OpenSearch"
for _ in $(seq 1 30); do
  if docker exec opensearch curl -fsS --max-time 3 http://127.0.0.1:9200/_cluster/health >/dev/null 2>&1; then
    break
  fi
  sleep 3
done

log "Health check"
"${OPS_DIR}/health-check.sh" || true

log "Startup prep complete"
