#!/usr/bin/env bash
# Apply wiki stack tuning from utilization-target.conf
set -euo pipefail

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${OPS_DIR}/.." && pwd)"
BACKUP_DIR="${REPO_DIR}/backup"
# shellcheck disable=SC1091
source "${OPS_DIR}/common.sh"
WIKI_DIR="${SFFWIKI_DIR}"
AI_DIR="${AI_EXTENSION_DIR}"
TARGET_FILE="${OPS_DIR}/utilization-target.conf"

# shellcheck disable=SC1090
source "${TARGET_FILE}"
ops_require_root
if [[ "${SFFWIKI_DRY_RUN:-0}" == 1 ]]; then
  ops_wiki up -d mariadb opensearch sffwiki
  if [[ "${SFFWIKI_PROFILE}" == full ]]; then
    ops_start_ai
  else
    ops_ai stop -t 20 api plugin source_worker registration_worker beat redis
  fi
  exit 0
fi


log() { echo "[install-server-tuning] $*"; }

if [[ "${STRESS_CPU_WORKERS:-0}" -gt 0 ]]; then
  if ! command -v stress-ng >/dev/null 2>&1; then
    log "Installing stress-ng"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq stress-ng
  fi
fi

"${OPS_DIR}/install-release-path.sh"

log "Installing health-check + MediaWiki cron"
chmod 755 "${OPS_DIR}/health-check.sh" "${OPS_DIR}/ollama-warm.sh" "${OPS_DIR}/mariadb-warm.sh" "${OPS_DIR}/redis-warm.sh"
ops_install_schedule "${OPS_DIR}/sffwiki-health.cron" /etc/cron.d/sffwiki-health
ops_install_schedule "${OPS_DIR}/sffwiki-mediawiki.cron" /etc/cron.d/sffwiki-mediawiki
touch /var/log/sffwiki-health.log
chmod 644 /var/log/sffwiki-health.log

log "Fixing backup timer paths"
install -d -m 755 /var/backups/export
cat > /var/backups/backup.conf <<EOF
# Managed by install-server-tuning.sh
SFFWIKI_BACKUP_SCRIPT=${SFFWIKI_CURRENT_RELEASE}/backup/scripts/wiki-backup.sh
AI_EXTENSION_BACKUP_SCRIPT=${SFFWIKI_CURRENT_RELEASE}/backup/scripts/ai-extension-backup.sh
EXPORT_ROOT=/var/backups/export
SFFWIKI_BACKUP_ROOT=/var/backups/sffwiki
AI_EXTENSION_BACKUP_ROOT=/var/backups/ai-extension
EOF
chmod 644 /var/backups/backup.conf

chmod 700 "${BACKUP_DIR}/scripts/wiki-backup.sh"
chmod 700 "${BACKUP_DIR}/scripts/ai-extension-backup.sh"
chmod 700 "${BACKUP_DIR}/scripts/daily-backup.sh"

cat > /etc/systemd/system/daily-backup.service <<EOF
[Unit]
Description=Daily backup (MediaWiki + AI Extension) for local sync
Documentation=file://${REPO_DIR}/backup/README.md
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
User=root
ExecStart=${SFFWIKI_CURRENT_RELEASE}/backup/scripts/daily-backup.sh
Nice=19
IOSchedulingClass=idle
EOF

ops_install_schedule "${BACKUP_DIR}/systemd/daily-backup.timer" /etc/systemd/system/daily-backup.timer

log "Installing optional utilization systemd units"
install -m 644 "${OPS_DIR}/systemd/sffwiki-utilization.service" /etc/systemd/system/sffwiki-utilization.service
install -m 644 "${OPS_DIR}/systemd/ollama-warm.service" /etc/systemd/system/ollama-warm.service
install -m 644 "${OPS_DIR}/systemd/ollama-warm-refresh.service" /etc/systemd/system/ollama-warm-refresh.service
ops_install_schedule "${OPS_DIR}/systemd/ollama-warm-refresh.timer" /etc/systemd/system/ollama-warm-refresh.timer

systemctl daemon-reload
ops_verify_service_command daily-backup.service "${SFFWIKI_CURRENT_RELEASE}/backup/scripts/daily-backup.sh"
systemctl enable --now daily-backup.timer
systemctl disable --now ollama-warm-refresh.timer 2>/dev/null || true

if [[ "${STRESS_CPU_WORKERS:-0}" -gt 0 ]]; then
  systemctl enable --now sffwiki-utilization.service
else
  log "Disabling CPU stress (STRESS_CPU_WORKERS=0)"
  systemctl disable --now sffwiki-utilization.service 2>/dev/null || true
fi

if [[ "${SFFWIKI_PROFILE}" == wiki-only ]]; then
  log "Explicit wiki-only profile: stopping AI services"
  ops_ai stop -t 20 api plugin source_worker registration_worker beat redis
else
  log "Full profile: maintaining API, MCP and configured registration services"
  ops_start_ai
fi

log "Recreating OpenSearch (${OPENSEARCH_HEAP}) + MariaDB (buffer ${MARIADB_BUFFER_POOL})"
cd "${WIKI_DIR}"
docker compose up -d --force-recreate opensearch mariadb
docker compose up -d sffwiki

log "Waiting for MariaDB..."
for _ in $(seq 1 30); do
  if docker exec mariadb mariadb-admin ping -u root --silent 2>/dev/null; then
    break
  fi
  sleep 2
done

log "Cleaning artificial Redis warm keys"
chmod +x "${OPS_DIR}/redis-cleanup.sh" "${OPS_DIR}/ollama-unload.sh"
"${OPS_DIR}/redis-cleanup.sh" || true

log "Warming MariaDB buffer pool"
"${OPS_DIR}/mariadb-warm.sh" || true

if [[ -n "${REDIS_WARM_MB:-0}" && "${REDIS_WARM_MB}" -gt 0 ]]; then
  log "Prefilling Redis (~${REDIS_WARM_MB}MB)"
  REDIS_WARM_MB="${REDIS_WARM_MB}" "${OPS_DIR}/redis-warm.sh" || true
fi

if [[ -n "${OLLAMA_WARM_MODEL:-}" ]]; then
  log "Loading Ollama warm model (${OLLAMA_WARM_MODEL})"
  systemctl enable --now ollama-warm.service
  systemctl restart ollama-warm.service || true
else
  log "Unloading Ollama models (RAM reserved for wiki)"
  systemctl disable --now ollama-warm.service 2>/dev/null || true
  "${OPS_DIR}/ollama-unload.sh" || true
fi

log "Done. Lean wiki profile from ${TARGET_FILE}:"
log "  OpenSearch heap:     ${OPENSEARCH_HEAP}"
log "  MariaDB buffer pool: ${MARIADB_BUFFER_POOL}"
if [[ -n "${OLLAMA_WARM_MODEL:-}" ]]; then
  log "  Ollama warm model:   ${OLLAMA_WARM_MODEL}"
else
  log "  Ollama warm model:   (disabled)"
fi
if [[ "${STRESS_CPU_WORKERS:-0}" -gt 0 ]]; then
  log "  CPU stress:          ${STRESS_CPU_WORKERS} workers @ ${STRESS_CPU_LOAD}%"
else
  log "  CPU stress:          (disabled)"
fi
log "  Deployment profile:  ${SFFWIKI_PROFILE}"
