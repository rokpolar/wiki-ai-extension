#!/usr/bin/env bash
# Shared private staging, portable advisory locking and atomic publication.
backup_begin() {
  [[ -z "${BACKUP_GROUP}" ]] || getent group "${BACKUP_GROUP}" >/dev/null || die 'Configured backup group does not exist'
  mkdir -p "${BACKUP_ROOT}"
  [[ ! -L "${BACKUP_ROOT}" ]] || die 'Backup root must not be a symlink'
  BACKUP_ROOT="$(cd "${BACKUP_ROOT}" && pwd -P)"
  # Keep verified previous backups readable to the configured sync group even
  # while a new private staging directory is written, or if that attempt fails.
  if [[ -n "${BACKUP_GROUP}" ]]; then
    chgrp "${BACKUP_GROUP}" "${BACKUP_ROOT}"
    chmod 750 "${BACKUP_ROOT}"
  else
    chmod 700 "${BACKUP_ROOT}"
  fi
  exec 9>"${BACKUP_ROOT}/.backup.lock"
  chmod 600 "${BACKUP_ROOT}/.backup.lock"
  python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' 9>&9 || die 'Another backup is running'
  _backup_previous="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "${BACKUP_ROOT}/latest")"
  _backup_attempt_dir="$(mktemp -d "${BACKUP_ROOT}/.incoming.XXXXXX")"
  _backup_latest_tmp=""
  _backup_link_tmp=""
  _backup_published=0
  trap cleanup_attempt EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
}
cleanup_attempt() {
  local status=$?
  trap - EXIT HUP INT TERM
  [[ -z "${_backup_latest_tmp:-}" ]] || rm -f -- "${_backup_latest_tmp}" || status=1
  [[ -z "${_backup_link_tmp:-}" ]] || rm -f -- "${_backup_link_tmp}" || status=1
  if [[ "${_backup_published:-0}" != 1 && -n "${_backup_attempt_dir:-}" && ! "${_backup_attempt_dir}" -ef "${BACKUP_ROOT}/latest" ]]; then
    rm -rf -- "${_backup_attempt_dir}" || status=1
  fi
  exit "${status}"
}
backup_publish() {
  local dest="$1" stamp final
  stamp="$(date '+%Y-%m-%d_%H%M%S').${dest##*.}"
  # Read every archive and re-verify checksums before making a backup visible.
  python3 "${SCRIPT_DIR}/backup-manifest.py" create "${dest}" --backup-id "${stamp}"
  python3 "${SCRIPT_DIR}/backup-manifest.py" verify "${dest}"
  final="${BACKUP_ROOT}/${stamp}"
  _backup_latest_tmp="$(mktemp "${BACKUP_ROOT}/.latest.XXXXXX")"
  printf '%s\n' "${stamp}" > "${_backup_latest_tmp}"
  if [[ -n "${BACKUP_GROUP}" ]]; then
    chgrp "${BACKUP_GROUP}" "${dest}" "${BACKUP_ROOT}"
    chgrp "${BACKUP_GROUP}" "${_backup_latest_tmp}"
    find "${dest}" -type f -exec chgrp "${BACKUP_GROUP}" {} +
    find "${dest}" -type f -exec chmod 640 {} +
    chmod 750 "${dest}" "${BACKUP_ROOT}"
    chmod 640 "${_backup_latest_tmp}"
  fi
  # Rename a unique directory, then atomically replace the authoritative pointer.
  [[ ! -e "${final}" && ! -L "${final}" ]] || die "Immutable backup ID already exists"
  mv "${dest}" "${final}"
  _backup_attempt_dir="${final}"
  _backup_link_tmp="${BACKUP_ROOT}/.latest-link.${stamp}"
  ln -s "${stamp}" "${_backup_link_tmp}"
  python3 -c 'import os,sys; os.replace(sys.argv[1], sys.argv[2])' "${_backup_link_tmp}" "${BACKUP_ROOT}/latest"
  _backup_published=1
  mv -f "${_backup_latest_tmp}" "${BACKUP_ROOT}/latest.txt"
  if [[ "${RETENTION_DAYS}" =~ ^[0-9]+$ ]] && [[ "${RETENTION_DAYS}" -gt 0 ]]; then
    local export_root pins pin
    export_root="${EXPORT_ROOT:-}"
    if [[ -z "${EXPORT_ROOT+x}" ]]; then
      # Individual backups must use the same configured export as the daily job.
      export_root="$(
        if [[ -f "${SFFWIKI_BACKUP_CONFIG:-/var/backups/backup.conf}" ]]; then
          source "${SFFWIKI_BACKUP_CONFIG:-/var/backups/backup.conf}"
        fi
        printf '%s' "${EXPORT_ROOT:-/var/backups/export}"
      )"
    fi
    [[ -n "${export_root}" ]] || die 'Empty export root; retention stopped'
    pins="$(python3 "${SCRIPT_DIR}/export-backup.py" --protect-backup-root "${BACKUP_ROOT}" "${export_root}/manifest.json")" || die 'Cannot validate export pins; retention stopped'
    local arguments=("${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d ! -name '.*' -mtime "+${RETENTION_DAYS}" ! -path "${final}" ! -path "${_backup_previous}")
    while IFS= read -r pin; do
      [[ -z "${pin}" ]] || arguments+=(! -path "${pin}")
    done <<< "${pins}"
    find "${arguments[@]}" -print -exec rm -rf {} +
  fi
}
