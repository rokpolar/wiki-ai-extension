"""Load the server's dependency-free contract for all local execution paths."""

import importlib.util
from pathlib import Path

_path = Path(__file__).resolve().parents[1] / "backend/app/automation_contract.py"
_spec = importlib.util.spec_from_file_location("sffwiki_execution_contract", _path)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
execution = _module.execution
from_manifest = _module.from_manifest
DRAFT_BACKEND = _module.DRAFT_BACKEND
