"""Import every application module in a fresh interpreter to expose import cycles."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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


def _import_in_fresh_interpreter(module, workdir):
    # Do not inherit a developer's database paths or read a local backend/.env.
    workdir.mkdir()
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND),
        "PLUGIN_DB_PATH": str(workdir / "plugin.sqlite3"),
        "AUTO_APPROVAL_DB_PATH": str(workdir / "approvals.sqlite3"),
        "PLUGIN_REQUEST_LOG_PATH": "",
        "MW_SITE_URL": "https://wiki.test/w/",
        "MW_PUBLIC_URL": "https://wiki.test/w/",
        "PLUGIN_PUBLIC_URL": "https://plugin.test",
        "REDIS_URL": "redis://localhost:6379/0",
    }
    result = subprocess.run(
        [sys.executable, "-c", IMPORT_MODULE, module],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return None if result.returncode == 0 else f"{module}\n{result.stdout}\n{result.stderr}"


def test_application_modules_import_without_network(tmp_path):
    """Each module still gets its own interpreter, so an import cycle reachable from any
    entry point fails; the interpreters only run in parallel.
    """
    assert len(MODULES) > 100
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        failures = [
            failure
            for failure in pool.map(
                lambda pair: _import_in_fresh_interpreter(pair[1], tmp_path / str(pair[0])),
                enumerate(MODULES),
            )
            if failure
        ]
    assert not failures, "\n\n".join(failures)
