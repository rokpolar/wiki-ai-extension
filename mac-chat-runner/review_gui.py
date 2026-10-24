"""Read-only local dashboard for inspecting a mac-chat-runner state ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
VAR = ROOT / "var"
HOST = "127.0.0.1"
PORT = 8766


def latest_state() -> Path:
    candidates = [
        path
        for path in VAR.glob("*.json")
        if ".before-" not in path.name and not path.name.startswith("before-")
    ]
    if not candidates:
        raise FileNotFoundError(f"실행 기록이 없습니다: {VAR}")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def public_state(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    jobs = []
    for index, job in enumerate(data.get("jobs", [])):
        seed = job.get("seed") or {}
        result = job.get("result") or {}
        jobs.append(
            {
                # Keep nonces/client identifiers private, including on legacy
                # seedless rows. Index disambiguates absent/duplicate nonces.
                "job_id": hashlib.sha256(
                    f"{index}:{job.get('nonce', '')}".encode()
                ).hexdigest(),
                "row": seed.get("source_row"),
                "seed_id": seed.get("seed_id", ""),
                "category": seed.get("category", ""),
                "manufacturer": seed.get("manufacturer", ""),
                "product_name": seed.get("product_name", ""),
                "model": seed.get("model", ""),
                "official_source_url": seed.get("official_source_url", ""),
                "wiki_status": seed.get("wiki_status", ""),
                "wiki_match_title": seed.get("wiki_match_title", ""),
                "note": seed.get("note", ""),
                "prompt_sha256": job.get("prompt_sha256", ""),
                "prompt_version": (job.get("intent") or {}).get("prompt_version", ""),
                "state": job.get("state", "unknown"),
                "reason": job.get("reason", ""),
                "outcome": result.get("outcome", ""),
                "item_id": result.get("item_id", ""),
                "draft_id": result.get("draft_id", ""),
                "revision_id": result.get("revision_id"),
                "result_reason": result.get("reason", ""),
                "conversation_url": job.get("conversation_url", ""),
                "completed_at": job.get("completed_at"),
                "history": [
                    {
                        "state": attempt.get("state", ""),
                        "reason": attempt.get("reason", ""),
                    }
                    for attempt in job.get("history", [])
                ],
            }
        )
    return {
        "intent": data.get("intent"),
        "intent_migration_required": bool(data.get("intent_migration_required")),
        "paused": bool(data.get("paused")),
        "state_path": str(path.resolve()),
        "jobs": jobs,
    }


def handler_for(state_path: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status: int, body: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
                "style-src 'self'; script-src 'self'; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != f"{HOST}:{PORT}":
                self.reply(404, b"not_found", "text/plain; charset=utf-8")
                return
            origin = self.headers.get("Origin")
            if origin and origin != f"http://{HOST}:{PORT}":
                self.reply(403, b"origin_not_allowed", "text/plain; charset=utf-8")
                return

            route = urlsplit(self.path).path
            assets = {
                "/": (ROOT / "review_gui" / "index.html", "text/html; charset=utf-8"),
                "/app.js": (
                    ROOT / "review_gui" / "app.js",
                    "text/javascript; charset=utf-8",
                ),
                "/style.css": (
                    ROOT / "review_gui" / "style.css",
                    "text/css; charset=utf-8",
                ),
            }
            if route == "/api/state":
                try:
                    body = json.dumps(
                        public_state(state_path), ensure_ascii=False
                    ).encode("utf-8")
                except (OSError, json.JSONDecodeError) as exc:
                    self.reply(
                        503, str(exc).encode("utf-8"), "text/plain; charset=utf-8"
                    )
                    return
                self.reply(200, body, "application/json; charset=utf-8")
                return
            asset = assets.get(route)
            if not asset:
                self.reply(404, b"not_found", "text/plain; charset=utf-8")
                return
            try:
                body = asset[0].read_bytes()
            except OSError as exc:
                self.reply(500, str(exc).encode("utf-8"), "text/plain; charset=utf-8")
                return
            self.reply(200, body, asset[1])

        def do_POST(self):
            self.reply(405, b"read_only", "text/plain; charset=utf-8")

        def do_PUT(self):
            self.do_POST()

        def do_DELETE(self):
            self.do_POST()

    return Handler


def main():
    parser = argparse.ArgumentParser(description="mac-chat-runner 읽기 전용 검토 GUI")
    parser.add_argument(
        "--state", type=Path, help="열 실행 기록 JSON (기본: var의 최신 기록)"
    )
    args = parser.parse_args()
    state_path = (args.state or latest_state()).expanduser().resolve()
    if not state_path.is_file():
        parser.error(f"실행 기록을 찾을 수 없습니다: {state_path}")
    if os.name != "nt" and state_path.stat().st_mode & 0o077:
        print("안내: 실행 기록 파일 권한이 사용자 전용(0600)이 아닙니다.")
    server = ThreadingHTTPServer((HOST, PORT), handler_for(state_path))
    print(f"검토 GUI: http://{HOST}:{PORT}/")
    print(f"읽기 전용 실행 기록: {state_path}")
    print("종료하려면 Ctrl+C를 누르세요.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
