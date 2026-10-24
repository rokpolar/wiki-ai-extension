#!/usr/bin/env bash
# MediaWiki backup for sffwiki Docker stack.
# See backup/sffwiki.md and https://www.mediawiki.org/wiki/Manual:Backing_up_a_wiki

set -euo pipefail
umask 077

PATH=/bin:/sbin:/usr/bin:/usr/sbin
export PATH

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "${SCRIPT_DIR}/../../ops/common.sh"
source "${SCRIPT_DIR}/backup-common.sh"
: "${WIKI_DIR:=${SFFWIKI_DIR}}"
ENV_FILE="${WIKI_DIR}/backup.env"

if [[ -f "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
fi

: "${WIKI_DIR:=${WIKI_DIR}}"
: "${BACKUP_ROOT:=/var/backups/sffwiki}"
: "${MARIADB_CONTAINER:=mariadb}"
: "${MEDIAWIKI_CONTAINER:=sffwiki}"
: "${MYSQL_DATABASE:=sffwiki}"
: "${MYSQL_USER:=sffwikibot}"
: "${MYSQL_PASSWORD:=}"
: "${RETENTION_DAYS:=14}"
: "${WITH_XML_DUMP:=0}"
: "${BACKUP_GROUP=backup-sync}"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

die() {
  log "ERROR: $*"
  exit 1
}

require_container() {
  local name="$1"
  if ! docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null | grep -q true; then
    die "Container '${name}' is not running. Start with: cd ${WIKI_DIR} && docker compose up -d"
  fi
}

mysql_lock_opt() {
  if docker exec "${MARIADB_CONTAINER}" mysql --version 2>&1 | grep -qE 'mysql[[:space:]]+Ver 8\.0\.32'; then
    echo "--lock-tables --add-locks"
  else
    echo "--single-transaction"
  fi
}

main() {
  [[ -n "${MYSQL_PASSWORD}" ]] || die "MYSQL_PASSWORD is empty. Set it in ${ENV_FILE}"

  require_container "${MARIADB_CONTAINER}"
  require_container "${MEDIAWIKI_CONTAINER}"

  backup_begin
  local dest="${_backup_attempt_dir}" lock_opt
  lock_opt="$(mysql_lock_opt)"
  log "Backup destination: ${dest}"

  log "Dumping MariaDB database '${MYSQL_DATABASE}'..."
  if MYSQL_PWD="${MYSQL_PASSWORD}" docker exec -e MYSQL_PWD="${MYSQL_PASSWORD}" "${MARIADB_CONTAINER}" \
    mariadb-dump --no-tablespaces \
      ${lock_opt} \
      --events --triggers --routines \
      --add-drop-table --create-options \
      --extended-insert \
      --default-character-set=utf8mb4 \
      -u "${MYSQL_USER}" \
      -h localhost \
      "${MYSQL_DATABASE}" \
    | gzip -9 > "${dest}/database.sql.gz";
  then
    log "Database dump OK ($(du -h "${dest}/database.sql.gz" | awk '{print $1}'))"
  else
    die "Database dump failed"
  fi

  log "Archiving LocalSettings.php, images/, extensions/..."
  tar -C "${WIKI_DIR}" -czf "${dest}/filesystem.tar.gz" \
    LocalSettings.php \
    images \
    extensions
  log "Filesystem archive OK ($(du -h "${dest}/filesystem.tar.gz" | awk '{print $1}'))"

  if [[ "${WITH_XML_DUMP}" == "1" ]]; then
    log "Creating XML content dump (dumpBackup.php)..."
    if docker exec "${MEDIAWIKI_CONTAINER}" \
      php maintenance/run.php dumpBackup.php --full --quiet \
      | gzip -9 > "${dest}/wiki.xml.gz";
    then
      log "XML dump OK ($(du -h "${dest}/wiki.xml.gz" | awk '{print $1}'))"
    else
      rm -f "${dest}/wiki.xml.gz"
      log "WARN: Optional XML dump failed; no incomplete XML is included"
    fi
  fi

  backup_publish "${dest}"

  log "Backup finished successfully"
}

main "$@"
