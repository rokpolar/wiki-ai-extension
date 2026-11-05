"""Durable ledger and delivery state transitions."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from prompts import PROMPT_VERSION, ROOT, make_prompt
from protocol import validate_report
from server_receipts import verify_submission


class Ledger:
    def __init__(
        self,
        path: Path,
        count: int,
        deadline_sec: int = 1800,
        seed: dict | None = None,
        *,
        mode=None,
        account=None,
        wiki=None,
        migrate_legacy=False,
        run_key=None,
        draft_backend=None,
    ):
        self.path = path
        self.lock = threading.Lock()
        self.deadline_sec = deadline_sec
        existing = path.exists()
        if existing:
            self.data = json.loads(path.read_text(encoding="utf-8"))
            stored_seed = self.data.get("seed_source")
            # A resumed ledger already contains the frozen seed rows. Requiring
            # the original workbook again makes recovery depend on its old path
            # and can prevent restarting after a machine or workspace move.
            # If a workbook is supplied, still reject any hash mismatch.
            if seed and (not stored_seed or stored_seed["sha256"] != seed["sha256"]):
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
        intent = self.data.get("intent")
        if intent and (
            not intent.get("policy_version") or not intent.get("schema_version")
        ):
            if not migrate_legacy:
                self.data["paused"] = True
                self.data["intent_migration_required"] = True
                intent = None
            else:
                if not (mode and account and wiki):
                    raise ValueError("mode_account_wiki_required")
                for field, supplied in (
                    ("mode", mode),
                    ("account", account),
                    ("wiki", wiki),
                ):
                    if self.data["intent"].get(field) != supplied:
                        raise ValueError(f"immutable_run_intent:{field}")
                intent.update(
                    policy_version="2026-10-24.1", schema_version="2026-10-24.1"
                )
        if intent:
            for field, supplied in (
                ("mode", mode),
                ("account", account),
                ("wiki", wiki),
                ("run_key", run_key),
                ("draft_backend", draft_backend),
            ):
                if supplied is not None and supplied != intent[field]:
                    raise ValueError(f"immutable_run_intent:{field}")
        elif not path.exists() or migrate_legacy:
            if mode not in {"draft", "publish"} or not account or not wiki:
                raise ValueError("mode_account_wiki_required")
            intent = {
                "mode": mode,
                "account": account,
                "wiki": wiki,
                "run_key": run_key or "firefox-" + secrets.token_hex(16),
                "prompt_version": PROMPT_VERSION,
                "draft_backend": draft_backend or "mediawiki",
                "policy_version": "2026-10-24.1",
                "schema_version": "2026-10-24.1",
            }
            self.data["intent"] = intent
            self.data["version"] = 2
            # Migration records intent only; uncertain jobs never return to pending.
            if migrate_legacy:
                self.data["legacy_migrated_at"] = time.time()
                self.data["paused"] = any(
                    j["state"] == "needs_review" for j in self.data["jobs"]
                )
        else:
            self.data["paused"] = True
            self.data["intent_migration_required"] = True
        if intent:
            if migrate_legacy:
                self.data["legacy_migrated_at"] = time.time()
            self.data.pop("intent_migration_required", None)
            template = None
            for job in self.data["jobs"]:
                if "seed" in job and "prompt" not in job and job["state"] == "pending":
                    if existing and not migrate_legacy:
                        raise ValueError(
                            "frozen_prompt_missing_requires_explicit_migration"
                        )
                    if template is None:
                        template = (ROOT / "SEED_PROMPT.md").read_text(encoding="utf-8")
                    job["intent"] = dict(intent)
                    job["prompt_template"] = template
                    job["prompt"] = make_prompt(job)
                    job["prompt_sha256"] = hashlib.sha256(
                        job["prompt"].encode()
                    ).hexdigest()
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = self.path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as handle:
            os.chmod(temp, 0o600)
            json.dump(self.data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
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
                        "intent": self.data.get("intent"),
                        "intent_migration_required": bool(
                            self.data.get("intent_migration_required")
                        ),
                        "active": any(
                            j["state"] in {"claimed", "submitted"} for j in jobs
                        ),
                        "pending_count": sum(j["state"] == "pending" for j in jobs),
                        "needs_review_count": sum(
                            j["state"] == "needs_review" for j in jobs
                        ),
                        "total_count": len(jobs),
                    }
                else:
                    result = json.loads(json.dumps(self.data))
            elif action == "stop":
                self.data["paused"] = True
                result = {"paused": True}
            elif action == "reconcile":
                verified = 0
                for job in self.data["jobs"]:
                    if job.get("result", {}).get("submission") and not job.get(
                        "server_verified"
                    ):
                        try:
                            job["server_receipt"] = verify_submission(
                                self.data["intent"], job["seed"], job["result"]
                            )
                        except (ValueError, OSError, json.JSONDecodeError):
                            continue
                        job.update(state="reported", server_verified=True)
                        job.pop("reason", None)
                        verified += 1
                result = {"verified": verified}
            elif action == "resume_pending":
                # Continue unrelated seed rows while preserving already isolated
                # approval-required rows for operator review. Never resume an
                # uncertain delivery or a newly blocked batch result.
                active = any(
                    j["state"] in {"claimed", "submitted"} for j in self.data["jobs"]
                )
                held = [j for j in self.data["jobs"] if j["state"] == "needs_review"]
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
                intent = dict(self.data["intent"])
                template = job.get("prompt_template")
                job.clear()
                job.update(
                    nonce=secrets.token_hex(16), state="pending", history=history
                )
                if seed_row:
                    job["seed"] = seed_row
                job.update(intent=intent, prompt_template=template)
                job["prompt"] = make_prompt(job)
                job["prompt_sha256"] = hashlib.sha256(
                    job["prompt"].encode()
                ).hexdigest()
                self.data["paused"] = False
                result = {"resumed": True, "nonce": job["nonce"]}
            elif action == "claim":
                if not self.data.get("intent") or self.data.get(
                    "intent_migration_required"
                ):
                    raise ValueError("legacy_intent_migration_required")
                if not self.data.get("seed_source"):
                    raise ValueError("gallery_runner_archived")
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
                        if hashlib.sha256(
                            job["prompt"].encode()
                        ).hexdigest() != job.get("prompt_sha256"):
                            raise ValueError("frozen_prompt_hash_mismatch")
                        job["connection_name"] = self.data.get("connection_name", "")
                        job.update(
                            state="claimed",
                            client=client,
                            deadline=time.time() + self.deadline_sec,
                        )
                        result = {"job": {**job, "prompt": job["prompt"]}}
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
                if (
                    action == "result"
                    and job["state"] in {"reported", "needs_review"}
                    and job.get("result")
                ):
                    # Lost HTTP acknowledgements can retry the same result, never the prompt.
                    if job["result"] != request.get("result"):
                        raise ValueError("result_conflict")
                    result = {"accepted": True, "paused": self.data["paused"]}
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
                    if (
                        self.data.get("intent", {}).get("mode") == "draft"
                        and report["outcome"] == "published"
                    ):
                        raise ValueError("draft_intent_publication_forbidden")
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
                    if self.data.get("intent", {}).get(
                        "draft_backend"
                    ) == "mediawiki" and report["outcome"] in {
                        "published",
                        "draft_reported",
                        "done",
                    }:
                        try:
                            job["server_receipt"] = verify_submission(
                                self.data["intent"], job["seed"], report
                            )
                            job["server_verified"] = True
                        except (ValueError, OSError, json.JSONDecodeError) as exc:
                            job.update(
                                state="needs_review",
                                server_verified=False,
                                reason=str(exc)[:200],
                            )
                            self.data["paused"] = True
                    if report["outcome"] in {"blocked", "empty"}:
                        self.data["paused"] = True
                    result = {"accepted": True, "paused": self.data["paused"]}
            else:
                raise ValueError("unknown_action")
            if action != "status" or expired:
                self.save()
            return result
