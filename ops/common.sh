#!/usr/bin/env bash
# Source this from every lifecycle/backup entry point. No optional services are enabled implicitly.
OPS_REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
if [[ -f "${SFFWIKI_OPS_CONFIG:-/etc/sffwiki/operations.conf}" ]]; then
  source "${SFFWIKI_OPS_CONFIG:-/etc/sffwiki/operations.conf}"
fi
: "${SFFWIKI_CURRENT_RELEASE:=/opt/sffwiki/current}"
: "${AI_EXTENSION_DIR:=${OPS_REPO_DIR}}"
: "${FILTER_EXTENSION_DIR:=${AI_EXTENSION_DIR}/filter-extension}"
: "${REFURB_EXTENSION_DIR:=/home/ubuntu/projects/refurb-extension}"
: "${SFFWIKI_DIR:=/home/ubuntu/projects/sffwiki_docker}"
: "${SFFWIKI_PROFILE:=full}"
: "${AUTO_APPROVAL_ENABLED:=false}"
: "${COMPOSE_PROJECT_NAME:=wiki_ai_extension}"
: "${FILTER_COMPOSE_PROJECT_NAME:=wiki_filter_extension}"
case "${SFFWIKI_PROFILE}" in full|wiki-only) ;; *) echo 'Invalid SFFWIKI_PROFILE' >&2; return 1 ;; esac
case "${AUTO_APPROVAL_ENABLED}" in true|false) ;; *) echo 'Invalid AUTO_APPROVAL_ENABLED' >&2; return 1 ;; esac
ops_run() {
  if [[ "${SFFWIKI_DRY_RUN:-0}" == 1 ]]; then printf '%q ' "$@"; printf '\n'; else "$@"; fi
}
ops_require_root() {
  [[ "${SFFWIKI_DRY_RUN:-0}" == 1 || "$(id -u)" == 0 ]] || { echo 'Run as root' >&2; exit 1; }
}
ops_verify_service_command() {
  local unit="$1" expected="$2" actual
  actual="$(systemctl show "${unit}" --property=ExecStart --value)" || return 1
  # Inspect the loaded command: a drop-in can override a correct base unit.
  # Do not print argv, which may contain private operator configuration.
  python3 -c '
import re, sys
commands = [path.strip() for path in re.findall(r"\{\s*path=([^;]+);", sys.stdin.read())]
if commands != [sys.argv[2]]:
    raise SystemExit(f"{sys.argv[1]}: loaded ExecStart differs from the canonical command; inspect FragmentPath and DropInPaths")
' "${unit}" "${expected}" <<< "${actual}"
}
ai_services() {
  printf '%s\n' redis api plugin source_worker
  if [[ "${AUTO_APPROVAL_ENABLED}" == true ]]; then printf '%s\n' registration_worker beat; fi
}
ops_ai() { ops_run docker compose -p "${COMPOSE_PROJECT_NAME}" -f "${AI_EXTENSION_DIR}/docker-compose.yml" "$@"; }
ops_filter() { ops_run docker compose -p "${FILTER_COMPOSE_PROJECT_NAME}" -f "${FILTER_EXTENSION_DIR}/docker-compose.yml" "$@"; }
ops_wiki() { ops_run docker compose -f "${SFFWIKI_DIR}/docker-compose.yml" "$@"; }
ops_start_ai() {
  local services=() name
  while IFS= read -r name; do services+=("${name}"); done < <(ai_services)
  ops_ai up -d "${services[@]}"
}
ops_start_filter() { ops_filter up -d redis filter_api; }
ops_wait() {
  if [[ "${SFFWIKI_DRY_RUN:-0}" == 1 ]]; then ops_run "$@"; return; fi
  local attempt
  for attempt in $(seq 1 30); do if "$@"; then return 0; fi; sleep 2; done
  echo 'Required dependency did not become ready' >&2; return 1
}

export AI_EXTENSION_DIR FILTER_EXTENSION_DIR REFURB_EXTENSION_DIR SFFWIKI_DIR SFFWIKI_PROFILE AUTO_APPROVAL_ENABLED
ops_install_schedule() {
  local source="$1" target="$2"
  if [[ ! -f "${target}" ]]; then install -m 644 "${source}" "${target}"; return; fi
  # Preserve deployed calendars and disabled/enabled state; change only known paths.
  python3 - "${target}" "${SFFWIKI_CURRENT_RELEASE}" <<'PY'
import pathlib, re, sys
path, release = pathlib.Path(sys.argv[1]), sys.argv[2]
text=path.read_text().replace('/home/ubuntu/projects/wiki_ai_extension', release)
text=re.sub(r'/[^\s]*/ops/(health-check|filter-refresh|refurb-refresh)\.sh', lambda m: release+'/ops/'+m.group(1)+'.sh', text)
path.write_text(text)
PY
}
