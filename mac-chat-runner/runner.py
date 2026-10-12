"""Loopback transport for the existing SFFWiki MCP queue, not a product database."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from seed import load_seed

ROOT = Path(__file__).resolve().parent
PORT = 8765
MAX_BODY = 1_000_000
OUTCOMES = {"draft_reported", "review", "done", "empty", "blocked"}


def make_prompt(job: dict) -> str:
    if "seed" in job:
        guide = (ROOT / "SEED_PROMPT.md").read_text(encoding="utf-8")
        if job.get("connection_name"):
            guide = (
                f"이번 실행에는 SFFWiki 연결 계정 이름 {json.dumps(job['connection_name'], ensure_ascii=False)}을 사용한다. 다른 연결로 바꾸지 않는다.\n"
                + guide
            )
        product = {
            key: job["seed"][key]
            for key in (
                "seed_id",
                "category",
                "manufacturer",
                "product_name",
                "model",
                "official_source_url",
                "wiki_match_title",
            )
            if key in job["seed"]
        }
        return (
            guide.replace("{{SEED_JSON}}", json.dumps(product, ensure_ascii=False))
            .replace("{{SEED_ID}}", job["seed"]["seed_id"])
            .replace("{{NONCE}}", job["nonce"])
        )
    guide = (ROOT / "CHAT_PROMPT.md").read_text(encoding="utf-8")
    return guide.replace("{{NONCE}}", job["nonce"])


class Ledger:
    def __init__(
        self, path: Path, count: int, deadline_sec: int = 1800, seed: dict | None = None
    ):
        self.path = path
        self.lock = threading.Lock()
        self.deadline_sec = deadline_sec
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))
            stored_seed = self.data.get("seed_source")
            if (seed is None) != (stored_seed is None) or (
                seed and stored_seed["sha256"] != seed["sha256"]
            ):
                raise ValueError(
                    "실행 기록과 seed 파일이 다릅니다. 새 기록 경로를 사용하세요."
                )
            # A restart never resends a request whose delivery might have succeeded.
            for job in self.data["jobs"]:
                if job["state"] in {"claimed", "submitted"}:
                    job.update(state="needs_review", reason="runner_restarted")
                    self.data["paused"] = True
        else:
            self.data = {
                "version": 1,
                "paused": False,
                "jobs": [
                    {"nonce": secrets.token_hex(16), "state": "pending"}
                    for _ in range(count)
                ],
            }
            if seed:
                self.data["seed_source"] = {
                    k: seed[k] for k in ("path", "sha256", "sheet")
                }
                self.data["jobs"] = [
                    {"nonce": secrets.token_hex(16), "state": "pending", "seed": p}
                    for p in seed["products"]
                ]
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = self.path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as handle:
            os.chmod(temp, 0o600)
            json.dump(self.data, handle, ensure_ascii=False, indent=2)
        temp.replace(self.path)

    def expire(self):
        changed = False
        for job in self.data["jobs"]:
            if (
                job["state"] in {"claimed", "submitted"}
                and time.time() > job["deadline"]
            ):
                job.update(state="needs_review", reason="response_timeout")
                self.data["paused"] = True
                changed = True
        return changed

    def rpc(self, request: dict) -> dict:
        with self.lock:
            expired = self.expire()
            action = request.get("action")
            if action == "status":
                if request.get("summary"):
                    jobs = self.data["jobs"]
                    result = {
                        "paused": self.data["paused"],
                        "active": any(j["state"] in {"claimed", "submitted"} for j in jobs),
                        "pending_count": sum(j["state"] == "pending" for j in jobs),
                        "needs_review_count": sum(j["state"] == "needs_review" for j in jobs),
                        "total_count": len(jobs),
                    }
                else:
                    result = json.loads(json.dumps(self.data))
            elif action == "stop":
                self.data["paused"] = True
                result = {"paused": True}
            elif action == "resume_pending":
                # Continue unrelated seed rows while preserving already isolated
                # approval-required rows for operator review. Never resume an
                # uncertain delivery or a newly blocked batch result.
                active = any(
                    j["state"] in {"claimed", "submitted"}
                    for j in self.data["jobs"]
                )
                held = [
                    j for j in self.data["jobs"] if j["state"] == "needs_review"
                ]
                blocked = any(
                    j.get("state") == "reported"
                    and j.get("result", {}).get("outcome") == "blocked"
                    for j in self.data["jobs"]
                )
                if (
                    not self.data["paused"]
                    or active
                    or not held
                    or any(j.get("reason") != "approval_required" for j in held)
                    or blocked
                ):
                    raise ValueError("pending_resume_requires_approval_only_holds")
                self.data["paused"] = False
                result = {
                    "resumed": True,
                    "held_for_review": len(held),
                    "pending_count": sum(
                        j["state"] == "pending" for j in self.data["jobs"]
                    ),
                }
            elif action == "resume_reported":
                # Explicit operator recovery only. Never recover uncertain delivery here.
                job = next(
                    (
                        j
                        for j in self.data["jobs"]
                        if j["nonce"] == request.get("nonce")
                    ),
                    None,
                )
                if not self.data["paused"] or any(
                    j["state"] in {"claimed", "submitted", "needs_review"}
                    for j in self.data["jobs"]
                ):
                    raise ValueError("manual_review_required")
                if (
                    not job
                    or job["state"] != "reported"
                    or job["result"]["outcome"] != "blocked"
                ):
                    raise ValueError("reported_block_required")
                if request.get("confirmed_no_writes") is not True:
                    raise ValueError("confirm_no_writes_required")
                connection = request.get("connection_name", "")
                if connection not in {"sffwiki", "Primary"}:
                    raise ValueError("connection_name_required")
                self.data["connection_name"] = connection
                history = job.get("history", []) + [
                    {k: v for k, v in job.items() if k != "history"}
                ]
                seed_row = job.get("seed")
                job.clear()
                job.update(
                    nonce=secrets.token_hex(16), state="pending", history=history
                )
                if seed_row:
                    job["seed"] = seed_row
                self.data["paused"] = False
                result = {"resumed": True, "nonce": job["nonce"]}
            elif action == "claim":
                client = request.get("client", "")
                if not isinstance(client, str) or not 8 <= len(client) <= 100:
                    raise ValueError("invalid_client")
                active = any(
                    j["state"] in {"claimed", "submitted"} for j in self.data["jobs"]
                )
                if self.data["paused"] or active:
                    result = {
                        "job": None,
                        "paused": self.data["paused"],
                        "active": active,
                    }
                else:
                    job = next(
                        (j for j in self.data["jobs"] if j["state"] == "pending"), None
                    )
                    if job:
                        job["connection_name"] = self.data.get("connection_name", "")
                        job.update(
                            state="claimed",
                            client=client,
                            deadline=time.time() + self.deadline_sec,
                        )
                        result = {"job": {**job, "prompt": make_prompt(job)}}
                    else:
                        result = {"job": None, "finished": True}
            elif action in {"submitted", "result", "abort"}:
                job = next(
                    (
                        j
                        for j in self.data["jobs"]
                        if j["nonce"] == request.get("nonce")
                    ),
                    None,
                )
                if not job or job.get("client") != request.get("client"):
                    raise ValueError("wrong_job_or_client")
                if action == "result" and job["state"] == "reported":
                    # Lost HTTP acknowledgements can retry the same result, never the prompt.
                    if job["result"] != request.get("result"):
                        raise ValueError("result_conflict")
                    result = {"accepted": True}
                elif job["state"] not in {"claimed", "submitted"}:
                    raise ValueError("job_not_active")
                elif action == "submitted":
                    job.update(state="submitted", submitted_at=time.time())
                    result = {"accepted": True}
                elif action == "abort":
                    reason = request.get("reason", "browser_stopped")
                    url = request.get("conversation_url", "")
                    if url:
                        parsed = urlsplit(url)
                        if parsed.scheme != "https" or parsed.netloc != "chatgpt.com":
                            raise ValueError("invalid_conversation_url")
                        job["conversation_url"] = url
                    job.update(state="needs_review", reason=str(reason)[:500])
                    self.data["paused"] = True
                    result = {"paused": True}
                else:
                    report = request.get("result")
                    validate_report(report, job["nonce"])
                    if "seed" in job and (
                        report["item_id"] != job["seed"]["seed_id"]
                        or report["outcome"] == "empty"
                    ):
                        raise ValueError("seed_result_mismatch")
                    url = request.get("conversation_url", "")
                    parsed = urlsplit(url)
                    if parsed.scheme != "https" or parsed.netloc != "chatgpt.com":
                        raise ValueError("invalid_conversation_url")
                    job.update(
                        state="reported",
                        result=report,
                        conversation_url=url,
                        completed_at=time.time(),
                    )
                    if report["outcome"] in {"blocked", "empty"}:
                        self.data["paused"] = True
                    result = {"accepted": True, "paused": self.data["paused"]}
            else:
                raise ValueError("unknown_action")
            if action != "status" or expired:
                self.save()
            return result


def validate_report(report: object, nonce: str):
    if not isinstance(report, dict) or set(report) != {
        "nonce",
        "outcome",
        "item_id",
        "draft_id",
        "reason",
    }:
        raise ValueError("invalid_report_fields")
    if report["nonce"] != nonce or report["outcome"] not in OUTCOMES:
        raise ValueError("invalid_report_identity")
    for name in ("item_id", "draft_id", "reason"):
        if not isinstance(report[name], str) or len(report[name]) > 2000:
            raise ValueError("invalid_report_value")
    if report["outcome"] == "draft_reported" and not (
        report["item_id"] and report["draft_id"]
    ):
        raise ValueError("draft_id_required")
    if report["outcome"] in {"review", "done"} and not report["item_id"]:
        raise ValueError("item_id_required")


def handler_for(ledger: Ledger, token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # Do not log authorization headers or product contexts.

        def reply(self, status: int, value: dict):
            payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            origin = self.headers.get("Origin", "")
            if origin.startswith("moz-extension://"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(payload)

        def do_OPTIONS(self):
            if self.path != "/rpc" or self.headers.get("Host") != f"127.0.0.1:{PORT}":
                self.reply(404, {"error": "not_found"})
                return
            origin = self.headers.get("Origin", "")
            if not origin.startswith("moz-extension://"):
                self.reply(403, {"error": "extension_only"})
                return
            requested_headers = {
                value.strip().lower()
                for value in self.headers.get("Access-Control-Request-Headers", "").split(",")
                if value.strip()
            }
            if self.headers.get("Access-Control-Request-Method") != "POST" or not requested_headers <= {
                "authorization", "content-type"
            }:
                self.reply(403, {"error": "invalid_preflight"})
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
            self.end_headers()

        def do_POST(self):
            if self.path != "/rpc" or self.headers.get("Host") != f"127.0.0.1:{PORT}":
                self.reply(404, {"error": "not_found"})
                return
            origin = self.headers.get("Origin", "")
            if origin and not origin.startswith("moz-extension://"):
                self.reply(403, {"error": "extension_only"})
                return
            if not secrets.compare_digest(
                self.headers.get("Authorization", ""), f"Bearer {token}"
            ):
                self.reply(401, {"error": "invalid_token"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_BODY:
                    raise ValueError("invalid_body_size")
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict):
                    raise ValueError("invalid_request")
                self.reply(200, ledger.rpc(request))
            except (ValueError, TypeError) as error:
                self.reply(400, {"error": str(error)})

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Mac Firefox 일반 Chat 초안 실행기")
    parser.add_argument(
        "--count",
        type=int,
        default=1,
        choices=range(1, 4),
        help="최대 제품 수 (기본 1)",
    )
    parser.add_argument("--state", type=Path, default=ROOT / "var" / "run.json")
    parser.add_argument(
        "--seed",
        type=Path,
        help="Excel의 Seed products 행만 처리 (count 대신 전체 행 사용)",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="실행 목록만 고정하고 서버는 시작하지 않음",
    )
    parser.add_argument("--status", action="store_true", help="로컬 실행 기록만 확인")
    args = parser.parse_args()
    if args.status:
        print(
            args.state.read_text(encoding="utf-8")
            if args.state.exists()
            else "실행 기록 없음"
        )
        return
    seed = load_seed(args.seed) if args.seed else None
    ledger = Ledger(args.state, args.count, seed=seed)
    if args.prepare_only:
        print(
            json.dumps(
                {
                    "state": str(args.state.resolve()),
                    "items": len(ledger.data["jobs"]),
                    "seed_source": ledger.data.get("seed_source"),
                },
                ensure_ascii=False,
            )
        )
        return
    token = secrets.token_urlsafe(32)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), handler_for(ledger, token))
    server.daemon_threads = True
    print(f"Mac 실행기: http://127.0.0.1:{PORT} (Ctrl+C로 종료)", flush=True)
    print(f"확장 기능 연결 토큰: {token}", flush=True)
    print(f"실행 기록: {args.state.resolve()}", flush=True)
    print(
        "Firefox에서 로그인된 일반 Chat 탭을 선택하고 확장 기능의 '작업 시작'을 누르세요. 제품별 작업 탭은 완료 후 닫힙니다.",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
