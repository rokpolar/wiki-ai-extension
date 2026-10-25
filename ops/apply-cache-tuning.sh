#!/usr/bin/env bash
# Apply 24GB cache profile (wiki + AI/filter extensions).
set -euo pipefail

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "${OPS_DIR}/common.sh"
TARGET_FILE="${OPS_DIR}/utilization-target.conf"
# shellcheck disable=SC1090
source "${TARGET_FILE}"
ops_require_root
if [[ "${SFFWIKI_DRY_RUN:-0}" == 1 ]]; then
  ops_wiki up -d mariadb opensearch sffwiki
  if [[ "${SFFWIKI_PROFILE}" == full ]]; then
    ops_start_ai
  else
    ops_ai stop -t 20 api plugin source_worker registration_worker beat redis
  fi
  exit 0
fi


log() { echo "[apply-cache-tuning] $*"; }

patch_compose_value() {
  local file="$1" pattern="$2" replacement="$3"
  if grep -qE -- "${pattern}" "${file}"; then
    sed -i -E "s|${pattern}|${replacement}|" "${file}"
  else
    echo "WARN: pattern not found in ${file}: ${pattern}" >&2
  fi
}

ensure_env_var() {
  local file="$1" key="$2" value="$3"
  if grep -q "^${key}=" "${file}" 2>/dev/null; then
    sed -i "s|^${key}=.*|${key}=${value}|" "${file}"
  else
    printf '\n%s=%s\n' "${key}" "${value}" >>"${file}"
  fi
}

log "Applying kernel cache tuning"
install -m 644 "${OPS_DIR}/sysctl-cache.conf" /etc/sysctl.d/99-sffwiki-cache.conf
sysctl --system >/dev/null 2>&1 || sysctl -p /etc/sysctl.d/99-sffwiki-cache.conf

log "Ensuring MediaWiki filesystem cache directory"
SETTINGS="${SFFWIKI_DIR}/LocalSettings.php"
if ! grep -q '^\$wgCacheDirectory = "\$IP/cache";' "${SETTINGS}"; then
  sed -i 's|#\$wgCacheDirectory = "\$IP/cache";|\$wgCacheDirectory = "\$IP/cache";|' "${SETTINGS}"
fi
if ! grep -q '^\$wgMessageCacheType = CACHE_ACCEL;' "${SETTINGS}"; then
  sed -i '/^\$wgMainCacheType = CACHE_ACCEL;/a $wgMessageCacheType = CACHE_ACCEL;' "${SETTINGS}"
fi
if ! grep -q '^\$wgParserCacheType = CACHE_ACCEL;' "${SETTINGS}"; then
  sed -i '/^\$wgMessageCacheType = CACHE_ACCEL;/a $wgParserCacheType = CACHE_ACCEL;' "${SETTINGS}"
fi
mkdir -p "${SFFWIKI_DIR}/cache"
chown -R www-data:www-data "${SFFWIKI_DIR}/cache" 2>/dev/null || true

log "Patching extension .env cache settings"
ensure_env_var "${FILTER_EXTENSION_DIR}/.env" "CACHE_TTL_SEC" "${FILTER_CACHE_TTL_SEC}"
ensure_env_var "${AI_EXTENSION_DIR}/.env" "CELERY_RESULT_EXPIRES" "${AI_CELERY_RESULT_EXPIRES}"
ensure_env_var "${REFURB_EXTENSION_DIR}/.env" "CRAWL_INTERVAL_SEC" "600"

log "Patching compose files"
patch_compose_value \
  "${SFFWIKI_DIR}/docker-compose.yml" \
  'OPENSEARCH_JAVA_OPTS=-Xms[0-9]+m -Xmx[0-9]+m' \
  "OPENSEARCH_JAVA_OPTS=-Xms${OPENSEARCH_HEAP} -Xmx${OPENSEARCH_HEAP}"
patch_compose_value \
  "${AI_EXTENSION_DIR}/docker-compose.yml" \
  '--maxmemory [0-9]+mb' \
  "--maxmemory ${REDIS_AI_MAXMEMORY}"
patch_compose_value \
  "${FILTER_EXTENSION_DIR}/docker-compose.yml" \
  '--maxmemory [0-9]+mb' \
  "--maxmemory ${REDIS_FILTER_MAXMEMORY}"
patch_compose_value \
  "${AI_EXTENSION_DIR}/docker-compose.yml" \
  'uvicorn app\.main:app --host 0\.0\.0\.0 --port 8000( --workers [0-9]+)?' \
  "uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${AI_UVICORN_WORKERS}"
patch_compose_value \
  "${FILTER_EXTENSION_DIR}/docker-compose.yml" \
  'uvicorn main:app --host 0\.0\.0\.0 --port 8000( --workers [0-9]+)?' \
  "uvicorn main:app --host 0.0.0.0 --port 8000 --workers ${FILTER_UVICORN_WORKERS}"
patch_compose_value \
  "${REFURB_EXTENSION_DIR}/docker-compose.yml" \
  '--maxmemory [0-9]+mb' \
  "--maxmemory ${REDIS_REFURB_MAXMEMORY}"
patch_compose_value \
  "${REFURB_EXTENSION_DIR}/docker-compose.yml" \
  'uvicorn main:app --host 0\.0\.0\.0 --port 8000( --workers [0-9]+)?' \
  "uvicorn main:app --host 0.0.0.0 --port 8000 --workers ${REFURB_UVICORN_WORKERS}"

log "Installing nginx static asset caches"
install -d -m 755 /var/cache/nginx/sffwiki /var/cache/nginx/ai-extension /var/cache/nginx/filter-extension /var/cache/nginx/refurb
install -m 644 "${SFFWIKI_DIR}/nginx/99-sffwiki-proxy-cache.conf" /etc/nginx/conf.d/99-sffwiki-proxy-cache.conf
NGINX_SITE="/etc/nginx/sites-enabled/sffwiki"
if ! grep -q 'sffwiki_static' "${NGINX_SITE}"; then
  sed -i '/location \/ {/i\
    location ~* \\.(?:css|js|png|jpg|jpeg|gif|ico|svg|webp|woff2?|ttf|eot)$ {\
        proxy_pass http://127.0.0.1:54321;\
        proxy_set_header Host $host;\
        proxy_set_header X-Real-IP $http_cf_connecting_ip;\
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\
        proxy_set_header X-Forwarded-Proto https;\
        proxy_cache sffwiki_static;\
        proxy_cache_valid 200 14d;\
        proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;\
        add_header X-Cache-Status $upstream_cache_status always;\
    }\
' "${NGINX_SITE}"
fi
if ! grep -q 'ai_extension_static' "${NGINX_SITE}"; then
  sed -i '/location \/ai-extension\/ {/i\
    location ~* ^/ai-extension/(static/.+\.(?:css|js|png|jpg|jpeg|gif|ico|svg|webp|woff2?|ttf|eot))$ {\
        proxy_pass http://127.0.0.1:49215/$1;\
        proxy_http_version 1.1;\
        proxy_set_header Host $host;\
        proxy_set_header X-Real-IP $http_cf_connecting_ip;\
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\
        proxy_set_header X-Forwarded-Proto $scheme;\
        proxy_cache ai_extension_static;\
        proxy_cache_valid 200 14d;\
        proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;\
        add_header X-Cache-Status $upstream_cache_status always;\
    }\
' "${NGINX_SITE}"
fi
if ! grep -q 'filter_extension_static' "${NGINX_SITE}"; then
  sed -i '/location \/filter-extension\/ {/i\
    location ~* ^/filter-extension/(static/.+\.(?:css|js|png|jpg|jpeg|gif|ico|svg|webp|woff2?|ttf|eot))$ {\
        proxy_pass http://127.0.0.1:49216/$1;\
        proxy_http_version 1.1;\
        proxy_set_header Host $host;\
        proxy_set_header X-Real-IP $http_cf_connecting_ip;\
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\
        proxy_set_header X-Forwarded-Proto $scheme;\
        proxy_set_header X-Forwarded-Prefix /filter-extension;\
        proxy_cache filter_extension_static;\
        proxy_cache_valid 200 14d;\
        proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;\
        add_header X-Cache-Status $upstream_cache_status always;\
    }\
' "${NGINX_SITE}"
fi
if ! grep -q 'refurb_static' "${NGINX_SITE}"; then
  sed -i '/location \/ {/i\
    location = /refurb {\
        return 301 https://$host/refurb/;\
    }\
    location ~* ^/refurb/(static/.+\\.(?:css|js|png|jpg|jpeg|gif|ico|svg|webp|woff2?|ttf|eot))$ {\
        proxy_pass http://127.0.0.1:49217/$1;\
        proxy_http_version 1.1;\
        proxy_set_header Host $host;\
        proxy_set_header X-Real-IP $http_cf_connecting_ip;\
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\
        proxy_set_header X-Forwarded-Proto $scheme;\
        proxy_set_header X-Forwarded-Prefix /refurb;\
        proxy_cache refurb_static;\
        proxy_cache_valid 200 14d;\
        proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;\
        add_header X-Cache-Status $upstream_cache_status always;\
    }\
    location /refurb/ {\
        proxy_pass http://127.0.0.1:49217/;\
        proxy_http_version 1.1;\
        proxy_set_header Host $host;\
        proxy_set_header X-Real-IP $http_cf_connecting_ip;\
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\
        proxy_set_header X-Forwarded-Proto $scheme;\
        proxy_set_header X-Forwarded-Prefix /refurb;\
        proxy_read_timeout 300s;\
        proxy_send_timeout 300s;\
    }\
' "${NGINX_SITE}"
fi
nginx -t
systemctl reload nginx

log "Recreating OpenSearch + MariaDB + wiki (PHP opcache/APCu)"
cd "${SFFWIKI_DIR}"
docker compose up -d --force-recreate opensearch mariadb sffwiki

log "Waiting for MariaDB"
for _ in $(seq 1 45); do
  if docker exec mariadb mariadb-admin ping -u root --silent 2>/dev/null; then
    break
  fi
  sleep 2
done

log "Recreating extension stacks (Redis + API; retired AI document worker excluded)"
if [[ "${SFFWIKI_PROFILE}" == full ]]; then ops_start_ai; fi
cd "${FILTER_EXTENSION_DIR}"
docker compose up -d --force-recreate redis filter_api
cd "${REFURB_EXTENSION_DIR}"
docker compose up -d --force-recreate redis refurb_api crawler

log "Warming MariaDB buffer pool"
"${OPS_DIR}/mariadb-warm.sh" || true

log "Waiting for OpenSearch"
for _ in $(seq 1 45); do
  if docker exec opensearch curl -fsS --max-time 3 http://127.0.0.1:9200/_cluster/health >/dev/null 2>&1; then
    break
  fi
  sleep 3
done

chmod +x "${OPS_DIR}/filter-warm.sh"
log "Warming filter-extension indexes into Redis"
"${OPS_DIR}/filter-warm.sh" || true

log "Done. Memory targets from ${TARGET_FILE}:"
log "  OpenSearch heap:        ${OPENSEARCH_HEAP}"
log "  MariaDB buffer pool:    ${MARIADB_BUFFER_POOL}"
log "  Redis AI:               ${REDIS_AI_MAXMEMORY}"
log "  Redis filter:           ${REDIS_FILTER_MAXMEMORY}"
log "  Redis refurb:           ${REDIS_REFURB_MAXMEMORY}"
log "  Filter cache TTL:       ${FILTER_CACHE_TTL_SEC}s"
log "  AI result retention:    ${AI_CELERY_RESULT_EXPIRES}s"
log "  API workers (AI/filter/refurb): ${AI_UVICORN_WORKERS}/${FILTER_UVICORN_WORKERS}/${REFURB_UVICORN_WORKERS}"
free -h | sed -n '1,2p'
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}' 2>/dev/null | head -12 || true
