#!/usr/bin/env bash
# Run MediaWiki + AI Extension backups and refresh /var/backups/export for local rsync pull.
# See backup/README.md

set -euo pipefail

PATH=/bin:/sbin:/usr/bin:/usr/sbin
export PATH

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
CONF_FILE="/var/backups/backup.conf"

if [[ -f "${CONF_FILE}" ]]; then
  # shellcheck disable=SC1090
  source "${CONF_FILE}"
fi

: "${SFFWIKI_BACKUP_SCRIPT:=${REPO_DIR}/backup/scripts/wiki-backup.sh}"
: "${AI_EXTENSION_BACKUP_SCRIPT:=${REPO_DIR}/backup/scripts/ai-extension-backup.sh}"
: "${EXPORT_ROOT:=/var/backups/export}"
: "${SFFWIKI_BACKUP_ROOT:=/var/backups/sffwiki}"
: "${AI_EXTENSION_BACKUP_ROOT:=/var/backups/ai-extension}"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

die() {
  log "ERROR: $*"
  exit 1
}

require_executable() {
  local path="$1"
  [[ -x "${path}" ]] || die "Backup script not executable: ${path}"
}

run_backup() {
  local label="$1"
  local script="$2"
  log "=== Starting ${label} backup ==="
  require_executable "${script}"
  "${script}"
  log "=== ${label} backup OK ==="
}

refresh_export() {
  local stamp
  stamp="$(date '+%Y-%m-%d_%H%M')"

  mkdir -p "${EXPORT_ROOT}"

  [[ -L "${SFFWIKI_BACKUP_ROOT}/latest" || -d "${SFFWIKI_BACKUP_ROOT}/latest" ]] \
    || die "MediaWiki latest backup missing: ${SFFWIKI_BACKUP_ROOT}/latest"
  [[ -L "${AI_EXTENSION_BACKUP_ROOT}/latest" || -d "${AI_EXTENSION_BACKUP_ROOT}/latest" ]] \
    || die "AI Extension latest backup missing: ${AI_EXTENSION_BACKUP_ROOT}/latest"

  ln -sfn "${SFFWIKI_BACKUP_ROOT}/latest" "${EXPORT_ROOT}/mediawiki"
  ln -sfn "${AI_EXTENSION_BACKUP_ROOT}/latest" "${EXPORT_ROOT}/ai-extension"

  cat > "${EXPORT_ROOT}/manifest.json" <<EOF
{
  "created_at": "$(date -Iseconds)",
  "stamp": "${stamp}",
  "hostname": "$(hostname -f 2>/dev/null || hostname)",
  "components": {
    "mediawiki": "${SFFWIKI_BACKUP_ROOT}/latest",
    "ai_extension": "${AI_EXTENSION_BACKUP_ROOT}/latest"
  }
}
EOF

  printf '%s\n' "${stamp}" > "${EXPORT_ROOT}/latest.txt"
  log "Export ready at ${EXPORT_ROOT}/ (mediawiki, ai-extension, manifest.json)"
}

main() {
  log "Daily backup started"
  run_backup "MediaWiki" "${SFFWIKI_BACKUP_SCRIPT}"
  run_backup "AI Extension" "${AI_EXTENSION_BACKUP_SCRIPT}"
  refresh_export
  log "Daily backup finished successfully"
}

main "$@"
