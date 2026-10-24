#!/usr/bin/env bash
set -euo pipefail
OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${OPS_DIR}/common.sh"
ops_require_root
ops_wait docker info
ops_wiki up -d mariadb opensearch
ops_wait docker exec mariadb mariadb-admin ping -u root --silent
ops_wiki up -d sffwiki
if [[ "${SFFWIKI_PROFILE}" == full ]]; then
  ops_start_ai
  ops_start_filter
fi
ops_wait docker exec opensearch curl -fsS --max-time 3 http://127.0.0.1:9200/_cluster/health
ops_run "${OPS_DIR}/health-check.sh"
