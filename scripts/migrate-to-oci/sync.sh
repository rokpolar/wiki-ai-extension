#!/usr/bin/env bash
# 로컬 Docker 상태 → OCI 서버 동기화
# 사용: ./scripts/migrate-to-oci/sync.sh [ssh-host]
set -euo pipefail

# shellcheck disable=SC1091
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../lib" && pwd)/paths.sh"

SSH_HOST="${1:-sffwiki}"
SFFWIKI_SRC="${SFFWIKI_SRC:-${SFFWIKI_DIR}}"
WIKI_AI_EXTENSION_SRC="${WIKI_AI_EXTENSION_SRC:-$(cd "$(dirname "$0")/../.." && pwd)}"
DUMP="/tmp/sffwiki_dump_fresh.sql"

if [[ -f "${SFFWIKI_DIR}/backup.env" ]]; then
  # shellcheck source=/dev/null
  source "${SFFWIKI_DIR}/backup.env"
fi
MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-$(grep ^MYSQL_ROOT_PASSWORD= "${SFFWIKI_DIR}/.env" 2>/dev/null | cut -d= -f2-)}"
if [[ -z "${MYSQL_ROOT_PASSWORD:-}" ]]; then
  echo "ERROR: MYSQL_ROOT_PASSWORD not set (export it or set in ~/projects/sffwiki_docker/.env)" >&2
  exit 1
fi

echo "==> Fresh DB dump from local mariadb..."
docker exec mariadb sh -c "mariadb-dump -u root -p\"$MYSQL_ROOT_PASSWORD\" --single-transaction --routines --triggers sffwiki" \
  > "$DUMP"
echo "    $(ls -lh "$DUMP" | awk '{print $5, $9}')"

echo "==> Sync sffwiki_docker → ${SSH_HOST}:~/projects/sffwiki_docker/"
rsync -avz --delete \
  --exclude '.DS_Store' \
  --exclude 'images/*' \
  "$SFFWIKI_SRC/" "${SSH_HOST}:~/projects/sffwiki_docker/"
# LocalSettings.php는 서버 $wgServer 유지 (덮어쓰지 않음)
rsync -avz \
  "$DUMP" "${SSH_HOST}:~/projects/sffwiki_docker/sffwiki_dump_fresh.sql"

echo "==> Sync wiki_ai_extension → ${SSH_HOST}:~/projects/wiki_ai_extension/"
rsync -avz --delete \
  --exclude '.DS_Store' \
  --exclude '.venv/' \
  --exclude 'venv/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude '.git/' \
  "$WIKI_AI_EXTENSION_SRC/" "${SSH_HOST}:~/projects/wiki_ai_extension/"

echo "==> Sync .env (secrets)"
rsync -avz "$WIKI_AI_EXTENSION_SRC/.env" "${SSH_HOST}:~/projects/wiki_ai_extension/.env"

echo "==> Done. Run restore on server:"
echo "    ssh ${SSH_HOST} 'bash ~/projects/wiki_ai_extension/scripts/migrate-to-oci/restore.sh'"
