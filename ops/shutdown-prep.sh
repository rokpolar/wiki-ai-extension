#!/usr/bin/env bash
# Graceful shutdown prep before stopping the cloud instance.
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo $0"
  exit 1
fi

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${OPS_DIR}/.." && pwd)"
# shellcheck disable=SC1091
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/paths.sh"
WIKI_DIR="${SFFWIKI_DIR}"
AI_DIR="${AI_EXTENSION_DIR}"
BACKUP_SCRIPT="${REPO_DIR}/backup/scripts/daily-backup.sh"

log() { echo "[shutdown-prep] $*"; }

log "Stopping background load generators"
systemctl stop sffwiki-utilization.service 2>/dev/null || true
systemctl stop ollama-warm.service 2>/dev/null || true

if [[ -x "${BACKUP_SCRIPT}" ]]; then
  log "Running pre-shutdown backup"
  "${BACKUP_SCRIPT}"
else
  log "Backup script missing, skipping"
fi

if docker inspect -f '{{.State.Running}}' mariadb 2>/dev/null | grep -q true; then
  log "Flushing MariaDB and dumping InnoDB buffer pool"
  docker exec mariadb sh -c '
    mariadb -u root -p"$MYSQL_ROOT_PASSWORD" -e "
      FLUSH TABLES;
      SET GLOBAL innodb_buffer_pool_dump_now=ON;
    "
  ' || true
fi

if docker inspect -f '{{.State.Running}}' ai_extension_redis 2>/dev/null | grep -q true; then
  log "Saving Redis snapshot"
  docker exec ai_extension_redis redis-cli SAVE >/dev/null 2>&1 || true
fi

log "Stopping AI Extension stack"
cd "${AI_DIR}"
docker compose stop -t 30

log "Stopping wiki stack (sffwiki -> mariadb/opensearch)"
cd "${WIKI_DIR}"
docker compose stop -t 60 sffwiki
docker compose stop -t 60 mariadb opensearch

log "Syncing filesystem"
sync

log "Shutdown prep complete. Safe to stop the instance."
log "On boot: containers with restart=unless-stopped will come back automatically."
