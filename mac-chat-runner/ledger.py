"""Durable ledger and delivery state transitions."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from prompts import make_prompt
from protocol import validate_report


class Ledger:
    def __init__(self, path: Path, count: int, deadline_sec: int = 1800, seed: dict | None = None):
        self.path = path
        self.lock = threading.Lock()
        self.deadline_sec = deadline_sec
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))
            stored_seed = self.data.get("seed_source")
            # A resumed ledger already contains the frozen seed rows. Requiring
            # the original workbook again makes recovery depend on its old path
            # and can prevent restarting after a machine or workspace move.
            # If a workbook is supplied, still reject any hash mismatch.
            if seed and (
                not stored_seed or stored_seed["sha256"] != seed["sha256"]
            ):
                raise ValueError("실행 기록과 seed 파일이 다릅니다. 새 기록 경로를 사용하세요.")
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
                    {"nonce": secrets.token_hex(16), "state": "pending"} for _ in range(count)
                ],
            }
            if seed:
                self.data["seed_source"] = {k: seed[k] for k in ("path", "sha256", "sheet")}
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
            if job["state"] in {"claimed", "submitted"} and time.time() > job["deadline"]:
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
                active = any(j["state"] in {"claimed", "submitted"} for j in self.data["jobs"])
                held = [j for j in self.data["jobs"] if j["state"] == "needs_review"]
                blocked = any(
                    j.get("state") == "reported" and j.get("result", {}).get("outcome") == "blocked"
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
                    "pending_count": sum(j["state"] == "pending" for j in self.data["jobs"]),
                }
            elif action == "resume_reported":
                # Explicit operator recovery only. Never recover uncertain delivery here.
                job = next(
                    (j for j in self.data["jobs"] if j["nonce"] == request.get("nonce")),
                    None,
                )
                if not self.data["paused"] or any(
                    j["state"] in {"claimed", "submitted", "needs_review"}
                    for j in self.data["jobs"]
                ):
                    raise ValueError("manual_review_required")
                if not job or job["state"] != "reported" or job["result"]["outcome"] != "blocked":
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
                job.update(nonce=secrets.token_hex(16), state="pending", history=history)
                if seed_row:
                    job["seed"] = seed_row
                self.data["paused"] = False
                result = {"resumed": True, "nonce": job["nonce"]}
            elif action == "claim":
                if not self.data.get("seed_source"):
                    raise ValueError("gallery_runner_archived")
                client = request.get("client", "")
                if not isinstance(client, str) or not 8 <= len(client) <= 100:
                    raise ValueError("invalid_client")
                active = any(j["state"] in {"claimed", "submitted"} for j in self.data["jobs"])
                if self.data["paused"] or active:
                    result = {
                        "job": None,
                        "paused": self.data["paused"],
                        "active": active,
                    }
                else:
                    job = next((j for j in self.data["jobs"] if j["state"] == "pending"), None)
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
                    (j for j in self.data["jobs"] if j["nonce"] == request.get("nonce")),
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
                        report["item_id"] != job["seed"]["seed_id"] or report["outcome"] == "empty"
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
