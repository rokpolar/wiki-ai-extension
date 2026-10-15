#!/usr/bin/env bash
# AI Extension Docker stack backup (.env, static assets, Redis).
# See backup/README.md

set -euo pipefail
umask 077

PATH=/bin:/sbin:/usr/bin:/usr/sbin
export PATH

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AI_EXTENSION_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
ENV_FILE="${AI_EXTENSION_DIR}/backup.env"

if [[ -f "${ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
fi

: "${AI_EXTENSION_DIR:=${AI_EXTENSION_DIR}}"
: "${BACKUP_ROOT:=/var/backups/ai-extension}"
: "${REDIS_CONTAINER:=ai_extension_redis}"
: "${WITH_REDIS:=1}"
: "${RETENTION_DAYS:=14}"
: "${BACKUP_GROUP:=backup-sync}"
: "${COMPOSE_PROJECT_NAME:=wiki_ai_extension}"
: "${PLUGIN_CONTAINER:=ai_extension_plugin}"

backup_volumes() {
  local dest="$1" image volume name
  image="$(docker inspect -f '{{.Config.Image}}' "${PLUGIN_CONTAINER}")"
  for name in plugin_data approval_data draft_data; do
    volume="$(docker volume ls --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME}" \
      --filter "label=com.docker.compose.volume=${name}" --format '{{.Name}}')"
    if [[ -z "${volume}" && "${name}" == "draft_data" ]]; then
      log "No legacy draft_data volume exists; skipping"
      continue
    fi
    [[ -n "${volume}" && "${volume}" != *$'\n'* ]] || die "Expected exactly one ${name} volume"
    log "Snapshotting ${name} (read-only source)..."
    docker run --rm --network none --read-only --tmpfs /tmp \
      --mount "type=volume,source=${volume},target=/source,readonly" \
      --mount "type=bind,source=${SCRIPT_DIR}/snapshot-data.py,target=/snapshot.py,readonly" \
      --entrypoint python "${image}" /snapshot.py /source | gzip -9 > "${dest}/${name}.tar.gz"
  done
}

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

die() {
  log "ERROR: $*"
  exit 1
}

require_file() {
  local path="$1"
  [[ -f "${path}" ]] || die "Required file not found: ${path}"
}

container_running() {
  local name="$1"
  docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null | grep -q true
}

backup_redis() {
  local dest="$1"
  if [[ "${WITH_REDIS}" != "1" ]]; then
    log "Skipping Redis backup (WITH_REDIS=${WITH_REDIS})"
    return 0
  fi

  if ! container_running "${REDIS_CONTAINER}"; then
    log "WARN: Redis container '${REDIS_CONTAINER}' is not running — skipping Redis dump"
    return 0
  fi

  log "Dumping Redis (${REDIS_CONTAINER})..."
  docker exec "${REDIS_CONTAINER}" redis-cli BGSAVE >/dev/null

  local waited=0
  while [[ "${waited}" -lt 30 ]]; do
    if docker exec "${REDIS_CONTAINER}" redis-cli LASTSAVE 2>/dev/null | grep -qE '^[0-9]+$'; then
      local save_in_progress
      save_in_progress="$(docker exec "${REDIS_CONTAINER}" redis-cli INFO persistence 2>/dev/null | grep -E '^rdb_bgsave_in_progress:' | cut -d: -f2 | tr -d '[:space:]\r' || true)"
      if [[ "${save_in_progress}" == "0" ]]; then
        break
      fi
    fi
    sleep 1
    waited=$((waited + 1))
  done

  if docker exec "${REDIS_CONTAINER}" test -f /data/dump.rdb 2>/dev/null; then
    docker cp "${REDIS_CONTAINER}:/data/dump.rdb" "${dest}/redis.rdb"
    gzip -9 "${dest}/redis.rdb"
    log "Redis dump OK ($(du -h "${dest}/redis.rdb.gz" | awk '{print $1}'))"
  else
    log "WARN: Redis dump.rdb not found — config backup still saved"
  fi
}

write_manifest() {
  local dest="$1"
  {
    printf 'backup_type=ai-extension\n'
    printf 'created_at=%s\n' "$(date -Iseconds)"
    printf 'source_dir=%s\n' "${AI_EXTENSION_DIR}"
    printf 'hostname=%s\n' "$(hostname -f 2>/dev/null || hostname)"
    printf '\n[files]\n'
    ls -lh "${dest}"
    printf '\n[docker compose ps]\n'
    if [[ -f "${AI_EXTENSION_DIR}/docker-compose.yml" ]]; then
      docker compose -f "${AI_EXTENSION_DIR}/docker-compose.yml" ps 2>/dev/null || true
    fi
  } > "${dest}/manifest.txt"
}

main() {
  require_file "${AI_EXTENSION_DIR}/docker-compose.yml"
  require_file "${AI_EXTENSION_DIR}/.env"

  local stamp dest sync_group=0
  stamp="$(date '+%Y-%m-%d_%H%M')"
  dest="${BACKUP_ROOT}/${stamp}"
  mkdir -p "${dest}"
  log "Backup destination: ${dest}"

  log "Archiving configuration (.env, docker-compose.yml)..."
  tar -C "${AI_EXTENSION_DIR}" -czf "${dest}/config.tar.gz" \
    .env \
    docker-compose.yml
  log "Config archive OK ($(du -h "${dest}/config.tar.gz" | awk '{print $1}'))"

  if [[ -d "${AI_EXTENSION_DIR}/backend/static" ]]; then
    log "Archiving backend/static/..."
    tar -C "${AI_EXTENSION_DIR}/backend" -czf "${dest}/static.tar.gz" static
    log "Static archive OK ($(du -h "${dest}/static.tar.gz" | awk '{print $1}'))"
  else
    log "WARN: backend/static not found — skipping static archive"
  fi

  backup_redis "${dest}"
  backup_volumes "${dest}"
  write_manifest "${dest}"

  # Keep files private while writing, then allow only the configured sync group.
  # Permission failures must stop the backup before updating the latest link.
  if getent group "${BACKUP_GROUP}" >/dev/null; then
    chgrp "${BACKUP_GROUP}" "${dest}" "${BACKUP_ROOT}"
    chmod 750 "${dest}" "${BACKUP_ROOT}"
    find "${dest}" -maxdepth 1 -type f -exec chgrp "${BACKUP_GROUP}" {} +
    find "${dest}" -maxdepth 1 -type f -exec chmod 640 {} +
    sync_group=1
  else
    log "WARN: Sync group '${BACKUP_GROUP}' not found — keeping the backup owner-only"
  fi

  printf '%s\n' "${stamp}" > "${BACKUP_ROOT}/latest.txt"
  if [[ "${sync_group}" == "1" ]]; then
    chgrp "${BACKUP_GROUP}" "${BACKUP_ROOT}/latest.txt"
    chmod 640 "${BACKUP_ROOT}/latest.txt"
  fi
  ln -sfn "${dest}" "${BACKUP_ROOT}/latest"

  if [[ "${RETENTION_DAYS}" =~ ^[0-9]+$ ]] && [[ "${RETENTION_DAYS}" -gt 0 ]]; then
    log "Pruning backups older than ${RETENTION_DAYS} days in ${BACKUP_ROOT}..."
    find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -mtime "+${RETENTION_DAYS}" -print -exec rm -rf {} +
  fi

  log "AI Extension backup finished successfully"
}

main "$@"
