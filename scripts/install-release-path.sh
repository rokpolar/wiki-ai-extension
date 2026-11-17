#!/usr/bin/env bash
# Point the stable release link at the release directory that holds this script.
# Changes only the link: no schedules, units or containers are touched.
set -euo pipefail
RELEASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
CURRENT_LINK="${SFFWIKI_CURRENT_RELEASE:-/opt/sffwiki/current}"
RELEASE_SOURCE="$(cd -- "${SFFWIKI_RELEASE_SOURCE:-${RELEASE_DIR}}" && pwd -P)"
if [[ "${SFFWIKI_DRY_RUN:-0}" == 1 ]]; then
  echo "current release: ${CURRENT_LINK} -> ${RELEASE_SOURCE}"
  exit 0
fi
[[ "$(id -u)" == 0 ]] || { echo 'Run as root' >&2; exit 1; }
install -d -m 755 "$(dirname "${CURRENT_LINK}")"
python3 - "${RELEASE_SOURCE}" "${CURRENT_LINK}" <<'PY'
import os, pathlib, sys, tempfile
source, target = pathlib.Path(sys.argv[1]).resolve(strict=True), pathlib.Path(sys.argv[2])
if target.exists() and not target.is_symlink():
    raise SystemExit('Current release path must be a symlink or absent')
temporary = target.with_name('.current-' + next(tempfile._get_candidate_names()))
try:
    temporary.symlink_to(source)
    os.replace(temporary, target)
finally:
    temporary.unlink(missing_ok=True)
PY
