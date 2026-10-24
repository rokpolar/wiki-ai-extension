#!/usr/bin/env bash
# Legacy: install wiki-only backup timer (use install-daily-backup.sh for combined backups).
set -euo pipefail

# shellcheck disable=SC1091
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/ops/common.sh"
WIKI_DIR="${WIKI_DIR:-${SFFWIKI_DIR}}"
WIKI_DIR="${WIKI_DIR:-${SFFWIKI_DIR}}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
"${AI_EXTENSION_DIR}/ops/install-release-path.sh"
BACKUP_DIR="${SFFWIKI_CURRENT_RELEASE}/backup"

chmod 700 "${BACKUP_DIR}/scripts/wiki-backup.sh"
chmod 700 "${BACKUP_DIR}/scripts/install-backup-timer.sh"

if [[ ! -f "${WIKI_DIR}/backup.env" ]]; then
  echo "Creating ${WIKI_DIR}/backup.env from backup/sffwiki.env.example"
  cp "${BACKUP_DIR}/sffwiki.env.example" "${WIKI_DIR}/backup.env"
  echo "Edit backup.env (MYSQL_PASSWORD, paths) before the first backup."
fi
chmod 600 "${WIKI_DIR}/backup.env"

install -d -m 700 /var/backups/sffwiki

install -m 644 "${BACKUP_DIR}/systemd/wiki-backup.service" /etc/systemd/system/wiki-backup.service
ops_install_schedule "${BACKUP_DIR}/systemd/wiki-backup.timer" /etc/systemd/system/wiki-backup.timer

systemctl daemon-reload
systemctl enable --now wiki-backup.timer
systemctl list-timers wiki-backup.timer --no-pager

echo "Installed. Manual run: sudo systemctl start wiki-backup.service"
echo "Logs: journalctl -u wiki-backup.service -n 50"
