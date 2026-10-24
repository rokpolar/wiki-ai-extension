#!/usr/bin/env bash
# Install a single stable path used by cron, systemd and backup configuration.
set -euo pipefail
OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${OPS_DIR}/common.sh"
ops_require_root
# Runtime configuration commonly points AI_EXTENSION_DIR at the old current
# symlink. Install this script's actual release unless an explicit source is given.
RELEASE_SOURCE="$(cd -- "${SFFWIKI_RELEASE_SOURCE:-${OPS_REPO_DIR}}" && pwd -P)"
if [[ "${SFFWIKI_DRY_RUN:-0}" == 1 ]]; then
  echo "current release: ${SFFWIKI_CURRENT_RELEASE} -> ${RELEASE_SOURCE}"
  exit 0
fi
install -d -m 755 "$(dirname "${SFFWIKI_CURRENT_RELEASE}")"
python3 - "${RELEASE_SOURCE}" "${SFFWIKI_CURRENT_RELEASE}" <<'PY'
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
