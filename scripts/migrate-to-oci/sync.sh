#!/usr/bin/env bash
# 로컬 Docker 상태 → OCI 서버 동기화
# 사용: ./scripts/migrate-to-oci/sync.sh [ssh-host]
set -euo pipefail

SSH_HOST="${1:-sffwiki}"
SFFWIKI_SRC="${SFFWIKI_SRC:-$HOME/sffwiki_docker}"
WIKI_AI_EXTENSION_SRC="${WIKI_AI_EXTENSION_SRC:-$(cd "$(dirname "$0")/../.." && pwd)}"
DUMP="/tmp/sffwiki_dump_fresh.sql"

if [[ -f "$HOME/sffwiki_docker/backup.env" ]]; then
  # shellcheck source=/dev/null
  source "$HOME/sffwiki_docker/backup.env"
fi
MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-$(grep ^MYSQL_ROOT_PASSWORD= "$HOME/sffwiki_docker/.env" 2>/dev/null | cut -d= -f2-)}"
if [[ -z "${MYSQL_ROOT_PASSWORD:-}" ]]; then
  echo "ERROR: MYSQL_ROOT_PASSWORD not set (export it or set in ~/sffwiki_docker/.env)" >&2
  exit 1
fi

echo "==> Fresh DB dump from local mariadb..."
docker exec mariadb sh -c "mariadb-dump -u root -p\"$MYSQL_ROOT_PASSWORD\" --single-transaction --routines --triggers sffwiki" \
  > "$DUMP"
echo "    $(ls -lh "$DUMP" | awk '{print $5, $9}')"

echo "==> Sync sffwiki_docker → ${SSH_HOST}:~/sffwiki_docker/"
rsync -avz --delete \
  --exclude '.DS_Store' \
  --exclude 'images/*' \
  "$SFFWIKI_SRC/" "${SSH_HOST}:~/sffwiki_docker/"
# LocalSettings.php는 서버 $wgServer 유지 (덮어쓰지 않음)
rsync -avz \
  "$DUMP" "${SSH_HOST}:~/sffwiki_docker/sffwiki_dump_fresh.sql"

echo "==> Sync wiki_ai_extension → ${SSH_HOST}:~/wiki_ai_extension/"
rsync -avz --delete \
  --exclude '.DS_Store' \
  --exclude '.venv/' \
  --exclude 'venv/' \
  --exclude '__pycache__/' \
  --exclude '.pytest_cache/' \
  --exclude '.git/' \
  "$WIKI_AI_EXTENSION_SRC/" "${SSH_HOST}:~/wiki_ai_extension/"

echo "==> Sync .env (secrets)"
rsync -avz "$WIKI_AI_EXTENSION_SRC/.env" "${SSH_HOST}:~/wiki_ai_extension/.env"

echo "==> Done. Run restore on server:"
echo "    ssh ${SSH_HOST} 'bash ~/wiki_ai_extension/scripts/migrate-to-oci/restore.sh'"
