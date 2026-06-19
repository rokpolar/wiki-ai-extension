#!/usr/bin/env bash
# Touch InnoDB pages so MariaDB buffer pool uses configured RAM.
set -euo pipefail

CONTAINER="${MARIADB_CONTAINER:-mariadb}"
DB="${MYSQL_DATABASE:-sffwiki}"

tables=$(docker exec "${CONTAINER}" mariadb -u root -N -e \
  "SELECT table_name FROM information_schema.tables WHERE table_schema='${DB}' AND engine='InnoDB';" 2>/dev/null || true)

for table in ${tables}; do
  docker exec "${CONTAINER}" mariadb -u root "${DB}" -e "CHECKSUM TABLE \`${table}\`;" >/dev/null 2>&1 || true
done

logger -t mariadb-warm "warmed InnoDB tables in ${DB}"
