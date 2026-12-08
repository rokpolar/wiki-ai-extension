"""Exercise real local HTTP faults; no paid provider or real credential is used."""

import argparse
import hashlib
import json
import os
import socket
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
import uvicorn

import sffwiki_rag.query as query_module
from sffwiki_rag.main import create_app
from sffwiki_rag.serving import ServingSettings

ROOT = Path(__file__).resolve().parents[3]


def run(index):
    state = {
        "mode": "drip",
        "calls": 0,
        "started": 0,
        "active": 0,
        "peak": 0,
        "disconnected": 0,
    }
    condition = threading.Condition()
    with closing(
        sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        evidence = db.execute(
            "SELECT id FROM evidence WHERE title='Phanteks T30-120' AND locator='infobox'"
        ).fetchone()[0]
        # Separate the query budget measurement from the initial regexp compilation.
        query_module.product_evidence(db, "Phanteks T30-120 두께")
        version = db.execute("SELECT version FROM manifest").fetchone()[0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            with condition:
                state["calls"] += 1
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
                mode = state["mode"]
            try:
                if mode == "drip":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    with condition:
                        state["started"] += 1
                        condition.notify_all()
                    try:
                        for _ in range(1000):
                            self.wfile.write(b" ")
                            self.wfile.flush()
                            time.sleep(0.01)
                    except (BrokenPipeError, ConnectionResetError):
                        with condition:
                            state["disconnected"] += 1
                            condition.notify_all()
                else:
                    answer = {
                        "answer": f"팬 두께는 30 mm입니다. [{evidence}]",
                        "status": "answered",
                        "quotes": [{"id": str(evidence)}],
                        "claims": [],
                        "checks": [],
                        "differences": [],
                        "decision_mode": "explanation",
                    }
                    envelope = {
                        "model": "local-serving-probe",
                        "choices": [
                            {
                                "finish_reason": "stop",
                                "message": {
                                    "content": json.dumps(answer, ensure_ascii=False)
                                },
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 10,
                            "completion_tokens": 1,
                            "total_tokens": 11,
                        },
                    }
                    body = json.dumps(envelope).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            finally:
                with condition:
                    state["active"] -= 1
                    condition.notify_all()

    provider = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    provider.daemon_threads = True
    provider_thread = threading.Thread(target=provider.serve_forever, daemon=True)
    provider_thread.start()
    endpoint = f"http://127.0.0.1:{provider.server_port}/v1/chat/completions"
    # Patch only this isolated probe process. Requests stay on loopback.
    os.environ["RAG_INDEX"] = str(index)
    os.environ["RAG_LLM_URL"] = endpoint
    os.environ["RAG_LLM_MODEL"] = "local-serving-probe"
    query_module.OPENAI_CHAT = endpoint
    query_module.openai_key = lambda: "local-test-only"
    settings = ServingSettings(
        timeout_seconds=0.5, max_provider_calls=1, max_concurrent_queries=2
    )
    app = create_app(settings)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    address = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    server_thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    server_thread.start()

    def call():
        started = time.monotonic()
        response = requests.post(
            address + "/v1/queries",
            json={"question": "Phanteks T30-120의 두께가 몇 mm야?"},
            timeout=5,
        )
        return {
            "status": response.status_code,
            "seconds": round(time.monotonic() - started, 4),
            "body": response.json(),
            "request_id_header": response.headers.get("X-Request-ID"),
        }

    try:
        deadline = time.monotonic() + 3
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started, "probe_api_start_failed"
        with ThreadPoolExecutor(max_workers=2) as pool:
            slow = [pool.submit(call) for _ in range(2)]
            with condition:
                assert condition.wait_for(
                    lambda: state["started"] == 2, timeout=2
                ), "provider_calls_not_started"
            overload = call()
            health = requests.get(address + "/health", timeout=2)
            slow_results = [future.result(timeout=3) for future in slow]
        with condition:
            assert condition.wait_for(
                lambda: state["disconnected"] == 2 and state["active"] == 0, timeout=2
            ), f"provider_io_not_cancelled: {state}; slow={slow_results}"
            state["mode"] = "reply"
        # Wait only for prior worker cleanup, never enqueue another slow operation.
        deadline = time.monotonic() + 1
        while True:
            exhausted = call()
            if exhausted["status"] != 429 or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        assert (
            overload["status"] == 429
            and overload["body"]["code"] == "query_capacity_exceeded"
        )
        assert health.status_code == 200
        assert all(
            result["status"] == 504
            and result["body"]["code"] == "query_deadline_exceeded"
            for result in slow_results
        )
        assert all(result["seconds"] < 1.5 for result in slow_results)
        assert (
            exhausted["status"] == 503
            and exhausted["body"]["code"] == "provider_call_budget_exhausted"
        )
        assert exhausted["body"]["limits"]["reserved_provider_calls"] == 1
        assert exhausted["body"]["limits"]["reported_chat_tokens"] == 11
        assert exhausted["body"]["limits"]["unknown_usage_calls"] == 0
        assert state["calls"] == 3 and state["peak"] == 2
        assert all(
            result["body"]["request_id"] == result["request_id_header"]
            for result in [*slow_results, overload, exhausted]
        )
        return {
            "provider": "local fault stub, no paid API",
            "index_version": version,
            "settings": settings.__dict__,
            "slow_queries": slow_results,
            "overload": overload,
            "health_during_load": health.json(),
            "call_budget": exhausted,
            "provider_state": dict(state),
        }
    finally:
        server.should_exit = True
        server_thread.join(timeout=3)
        provider.shutdown()
        provider.server_close()
        provider_thread.join(timeout=1)
        listener.close()
        assert not server_thread.is_alive(), "probe_api_did_not_stop"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.sqlite")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "outputs/rag/serving-probe.json"
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error("기존 결과를 보존합니다. 새 --output 경로를 지정하세요.")
    before = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((ROOT / "backend/sffwiki_rag").glob("*.py"))
    }
    result = run(args.index)
    after = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((ROOT / "backend/sffwiki_rag").glob("*.py"))
    }
    result.update(code_hashes=before, code_unchanged=before == after)
    assert result["code_unchanged"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "slow_statuses": [r["status"] for r in result["slow_queries"]],
                "capacity_status": result["overload"]["status"],
                "call_budget_status": result["call_budget"]["status"],
                "provider_calls": result["provider_state"]["calls"],
            }
        )
    )


if __name__ == "__main__":
    main()
