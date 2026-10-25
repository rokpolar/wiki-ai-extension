#!/usr/bin/env bash
set -euo pipefail
OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${OPS_DIR}/common.sh"
ops_require_root
ops_run "${AI_EXTENSION_DIR}/backup/scripts/daily-backup.sh"
ops_run docker exec mariadb sh -c 'mariadb -u root -p"$MYSQL_ROOT_PASSWORD" -e "FLUSH TABLES; SET GLOBAL innodb_buffer_pool_dump_now=ON;"'
if [[ "${SFFWIKI_PROFILE}" == full ]]; then
  ops_run docker exec ai_extension_redis redis-cli SAVE
  ops_ai stop -t 30 api plugin source_worker registration_worker beat redis
fi
ops_wiki stop -t 60 sffwiki
ops_wiki stop -t 60 mariadb opensearch
ops_run sync
