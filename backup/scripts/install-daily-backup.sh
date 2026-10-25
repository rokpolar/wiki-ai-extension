#!/usr/bin/env bash
# Install daily backup scripts, env files, and systemd timer on the server.
set -euo pipefail

# shellcheck disable=SC1091
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/ops/common.sh"
WIKI_DIR="${SFFWIKI_DIR}"
AI_DIR="${AI_EXTENSION_DIR}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
"${AI_EXTENSION_DIR}/ops/install-release-path.sh"
BACKUP_DIR="${SFFWIKI_CURRENT_RELEASE}/backup"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo ${SCRIPT_DIR}/install-daily-backup.sh"
  exit 1
fi

chmod 700 "${BACKUP_DIR}/scripts/ai-extension-backup.sh"
chmod 700 "${BACKUP_DIR}/scripts/daily-backup.sh"
chmod 700 "${BACKUP_DIR}/scripts/wiki-backup.sh"
chmod 700 "${BACKUP_DIR}/scripts/install-daily-backup.sh"

if [[ ! -f "${AI_DIR}/backup.env" ]]; then
  echo "Creating ${AI_DIR}/backup.env from backup/ai-extension.env.example"
  cp "${BACKUP_DIR}/ai-extension.env.example" "${AI_DIR}/backup.env"
fi
chmod 600 "${AI_DIR}/backup.env"

if [[ ! -f "${WIKI_DIR}/backup.env" ]]; then
  if [[ -f "${BACKUP_DIR}/sffwiki.env.example" ]]; then
    echo "Creating ${WIKI_DIR}/backup.env from backup/sffwiki.env.example"
    cp "${BACKUP_DIR}/sffwiki.env.example" "${WIKI_DIR}/backup.env"
    echo "Edit ${WIKI_DIR}/backup.env (MYSQL_PASSWORD) before the first backup."
  else
    echo "WARN: ${BACKUP_DIR}/sffwiki.env.example not found — create backup.env manually"
  fi
fi
if [[ -f "${WIKI_DIR}/backup.env" ]]; then
  chmod 600 "${WIKI_DIR}/backup.env"
fi

BACKUP_GROUP="${BACKUP_GROUP:-backup-sync}"
if ! getent group "${BACKUP_GROUP}" >/dev/null; then
  groupadd "${BACKUP_GROUP}"
fi
if id ubuntu >/dev/null 2>&1; then
  usermod -aG "${BACKUP_GROUP}" ubuntu
fi

install -d -m 750 -g "${BACKUP_GROUP}" /var/backups/sffwiki
install -d -m 750 -g "${BACKUP_GROUP}" /var/backups/ai-extension
install -d -m 750 -g "${BACKUP_GROUP}" /var/backups/export

cat > /var/backups/backup.conf <<EOF
# Managed by install-daily-backup.sh — paths for daily-backup.sh
SFFWIKI_BACKUP_SCRIPT=${BACKUP_DIR}/scripts/wiki-backup.sh
AI_EXTENSION_BACKUP_SCRIPT=${BACKUP_DIR}/scripts/ai-extension-backup.sh
EXPORT_ROOT=/var/backups/export
SFFWIKI_BACKUP_ROOT=/var/backups/sffwiki
AI_EXTENSION_BACKUP_ROOT=/var/backups/ai-extension
EOF
chmod 644 /var/backups/backup.conf

install -m 644 "${BACKUP_DIR}/systemd/daily-backup.service" /etc/systemd/system/daily-backup.service
ops_install_schedule "${BACKUP_DIR}/systemd/daily-backup.timer" /etc/systemd/system/daily-backup.timer

systemctl daemon-reload
ops_verify_service_command daily-backup.service "${SFFWIKI_CURRENT_RELEASE}/backup/scripts/daily-backup.sh"
systemctl enable --now daily-backup.timer

if systemctl is-enabled wiki-backup.timer >/dev/null 2>&1; then
  echo "Disabling legacy wiki-backup.timer (replaced by daily-backup.timer)"
  systemctl disable --now wiki-backup.timer || true
fi

systemctl list-timers daily-backup.timer --no-pager

echo ""
echo "Installed."
echo "  Manual run:  sudo systemctl start daily-backup.service"
echo "  Logs:        journalctl -u daily-backup.service -n 50"
echo "  Export dir:  /var/backups/export/  (for local rsync pull)"
echo "  Config:      /var/backups/backup.conf"
