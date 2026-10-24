#!/usr/bin/env bash
set -euo pipefail
umask 077
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/../../ops/common.sh"
CONF_FILE="${SFFWIKI_BACKUP_CONFIG:-/var/backups/backup.conf}"
if [[ -f "${CONF_FILE}" ]]; then source "${CONF_FILE}"; fi
: "${SFFWIKI_BACKUP_SCRIPT:=${AI_EXTENSION_DIR}/backup/scripts/wiki-backup.sh}"
: "${AI_EXTENSION_BACKUP_SCRIPT:=${AI_EXTENSION_DIR}/backup/scripts/ai-extension-backup.sh}"
: "${EXPORT_ROOT:=/var/backups/export}"
export EXPORT_ROOT  # Child component retention must protect this exact manifest.
: "${SFFWIKI_BACKUP_ROOT:=/var/backups/sffwiki}"
: "${AI_EXTENSION_BACKUP_ROOT:=/var/backups/ai-extension}"
: "${BACKUP_GROUP=backup-sync}"
[[ -z "${BACKUP_GROUP}" ]] || getent group "${BACKUP_GROUP}" >/dev/null
mkdir -p "${EXPORT_ROOT}"
[[ ! -L "${EXPORT_ROOT}" ]] || { echo 'Export root must be a directory' >&2; exit 1; }
if [[ -n "${BACKUP_GROUP}" ]]; then
  chgrp "${BACKUP_GROUP}" "${EXPORT_ROOT}"
  chmod 750 "${EXPORT_ROOT}"
else
  chmod 700 "${EXPORT_ROOT}"
fi
exec 8>"${EXPORT_ROOT}/.backup.lock"
python3 -c 'import fcntl; fcntl.flock(8, fcntl.LOCK_EX | fcntl.LOCK_NB)' 8>&8
"${SFFWIKI_BACKUP_SCRIPT}"
components=("${SFFWIKI_BACKUP_ROOT}")
if [[ "${SFFWIKI_PROFILE}" == full ]]; then
  "${AI_EXTENSION_BACKUP_SCRIPT}"
  components+=("${AI_EXTENSION_BACKUP_ROOT}")
fi
python3 "${SCRIPT_DIR}/export-backup.py" --group "${BACKUP_GROUP}" "${EXPORT_ROOT}/manifest.json" "${components[@]}"
printf 'Verified immutable backup manifest published\n'
