"""Import every application module in a fresh interpreter to expose import cycles."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
MODULES = sorted(
    ".".join(path.relative_to(BACKEND).with_suffix("").parts).removesuffix(".__init__")
    for path in (BACKEND / "app").rglob("*.py")
)
IMPORT_MODULE = """
import importlib
import socket
import sys

def blocked(*args, **kwargs):
    raise AssertionError("Application imports must not open network connections")

socket.socket.connect = blocked
socket.socket.connect_ex = blocked
socket.create_connection = blocked
socket.getaddrinfo = blocked
importlib.import_module(sys.argv[1])
"""


@pytest.mark.parametrize("module", MODULES)
def test_application_module_imports_without_network(module, tmp_path):
    # Do not inherit a developer's database paths or read a local backend/.env.
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND),
        "PLUGIN_DB_PATH": str(tmp_path / "plugin.sqlite3"),
        "AUTO_APPROVAL_DB_PATH": str(tmp_path / "approvals.sqlite3"),
        "PLUGIN_REQUEST_LOG_PATH": "",
        "MW_SITE_URL": "https://wiki.test/w/",
        "MW_PUBLIC_URL": "https://wiki.test/w/",
        "PLUGIN_PUBLIC_URL": "https://plugin.test",
        "REDIS_URL": "redis://localhost:6379/0",
    }
    result = subprocess.run(
        [sys.executable, "-c", IMPORT_MODULE, module],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, f"{module}\n{result.stdout}\n{result.stderr}"
