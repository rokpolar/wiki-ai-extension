#!/usr/bin/env bash
set -euo pipefail

WIKI_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

chmod 700 "${WIKI_DIR}/scripts/wiki-backup.sh"
chmod 700 "${WIKI_DIR}/scripts/install-backup-timer.sh"

if [[ ! -f "${WIKI_DIR}/backup.env" ]]; then
  echo "Creating ${WIKI_DIR}/backup.env from backup.env.example"
  cp "${WIKI_DIR}/backup.env.example" "${WIKI_DIR}/backup.env"
  echo "Edit backup.env (MYSQL_PASSWORD, paths) before the first backup."
fi
chmod 600 "${WIKI_DIR}/backup.env"

install -d -m 700 /var/backups/sffwiki

install -m 644 "${WIKI_DIR}/systemd/wiki-backup.service" /etc/systemd/system/wiki-backup.service
install -m 644 "${WIKI_DIR}/systemd/wiki-backup.timer" /etc/systemd/system/wiki-backup.timer

systemctl daemon-reload
systemctl enable --now wiki-backup.timer
systemctl list-timers wiki-backup.timer --no-pager

echo "Installed. Manual run: sudo systemctl start wiki-backup.service"
echo "Logs: journalctl -u wiki-backup.service -n 50"
