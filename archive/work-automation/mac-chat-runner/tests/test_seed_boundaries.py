import importlib.util
import json
import subprocess
import sys
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from ledger import Ledger  # noqa: E402
from protocol import validate_report  # noqa: E402


@pytest.mark.parametrize(
    "fixture",
    json.loads((Path(__file__).parent / "protocol-cases.json").read_text()),
    ids=lambda row: row["name"],
)
def test_shared_result_contract(fixture):
    packet = {
        "nonce": "nonce",
        "outcome": "draft_reported",
        "item_id": "seed",
        "draft_id": "draft",
        "reason": "",
        **fixture["changes"],
    }
    if fixture.get("repeat"):
        packet["reason"] = fixture["repeat"] * fixture["count"]
    if fixture["valid"]:
        validate_report(packet, "nonce")
    else:
        with pytest.raises(ValueError):
            validate_report(packet, "nonce")


def test_cli_requires_seed_without_creating_a_ledger(tmp_path):
    target = tmp_path / "state.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "runner.py"), "--state", str(target)],
        capture_output=True,
    )
    assert result.returncode == 2
    assert not target.exists()


def test_seed_never_accepts_gallery_empty_outcome(tmp_path):
    seed = {
        "path": "fixture.xlsx",
        "sha256": "hash",
        "sheet": "Seed products",
        "products": [{"seed_id": "only-product"}],
    }
    ledger = Ledger(
        tmp_path / "state.json",
        1,
        seed=seed,
        mode="publish",
        account="account-1",
        wiki="https://wiki.test",
    )
    job = ledger.rpc({"action": "claim", "client": "test-client"})["job"]
    result = {
        "nonce": job["nonce"],
        "outcome": "empty",
        "item_id": "only-product",
        "draft_id": "",
        "reason": "",
    }
    with pytest.raises(ValueError, match="seed_result_mismatch"):
        ledger.rpc(
            {
                "action": "result",
                "client": "test-client",
                "nonce": job["nonce"],
                "result": result,
            }
        )
    assert ledger.data["jobs"][0]["state"] == "claimed"


def test_gallery_ledger_can_be_inspected_but_never_claimed(tmp_path):
    ledger = Ledger(
        tmp_path / "legacy.json",
        1,
        mode="draft",
        account="account-1",
        wiki="https://wiki.test",
    )
    before = ledger.path.read_bytes()
    assert ledger.rpc({"action": "status"})["jobs"]
    with pytest.raises(ValueError, match="gallery_runner_archived"):
        ledger.rpc({"action": "claim", "client": "test-client"})
    assert ledger.path.read_bytes() == before


def test_review_projection_is_read_only_and_excludes_secrets(tmp_path):
    spec = importlib.util.spec_from_file_location("review_gui", ROOT / "review_gui.py")
    gui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gui)
    target = tmp_path / "state.json"
    target.write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "nonce": "secret",
                        "client": "secret",
                        "state": "needs_review",
                        "seed": {"product_name": "Case"},
                        "result": {"draft_id": "drf_1"},
                    }
                ]
            }
        )
    )
    before = target.read_bytes()
    result = gui.public_state(target)
    assert result["jobs"][0]["draft_id"] == "drf_1"
    assert "secret" not in json.dumps(result)
    assert target.read_bytes() == before


def test_review_http_rejects_other_origins_and_writes(tmp_path):
    spec = importlib.util.spec_from_file_location("review_http", ROOT / "review_gui.py")
    gui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gui)
    target = tmp_path / "state.json"
    target.write_text('{"jobs": []}')
    server = ThreadingHTTPServer(("127.0.0.1", 0), gui.handler_for(target))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, headers, expected in [
            ("GET", {"Host": "evil.test"}, 404),
            ("GET", {"Host": "127.0.0.1:8766", "Origin": "https://evil.test"}, 403),
            ("POST", {"Host": "127.0.0.1:8766"}, 405),
            ("GET", {"Host": "127.0.0.1:8766", "Origin": "http://127.0.0.1:8766"}, 200),
        ]:
            connection = HTTPConnection("127.0.0.1", server.server_port)
            connection.request(method, "/api/state", headers=headers)
            response = connection.getresponse()
            assert response.status == expected
            response.read()
            connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert target.read_text() == '{"jobs": []}'


def test_review_rows_have_unique_stable_ids_even_without_seeds_or_nonces(tmp_path):
    spec = importlib.util.spec_from_file_location("review_ids", ROOT / "review_gui.py")
    gui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gui)
    target = tmp_path / "legacy.json"
    target.write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "nonce": "nonce-one",
                        "state": "reported",
                        "seed": {"seed_id": "same"},
                    },
                    {
                        "nonce": "nonce-two",
                        "state": "reported",
                        "seed": {"seed_id": "same"},
                    },
                    {"state": "needs_review"},
                    {"state": "pending"},
                ]
            }
        )
    )
    first = gui.public_state(target)["jobs"]
    second = gui.public_state(target)["jobs"]
    assert len({row["job_id"] for row in first}) == 4
    assert [row["job_id"] for row in first] == [row["job_id"] for row in second]
    assert "nonce-one" not in json.dumps(first) and "nonce-two" not in json.dumps(first)
