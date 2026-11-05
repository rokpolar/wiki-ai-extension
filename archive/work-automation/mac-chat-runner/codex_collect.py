"""Bounded, resumable Codex subscription workers for SFFWiki collection.

The remote server owns product leases and publication idempotency. This runner
owns disjoint assignment and durable CLI evidence; model prose is never proof of
publication. No model API key, cookie handling or recurring scheduler is used.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import hashlib
import json
import os
import re
import selectors
import signal
import time
import subprocess
import threading
import uuid
from pathlib import Path

CONTRACT = "2026-10-24.1"
IDENTITY = ("category", "manufacturer", "model")
PROMPT_VERSION = "2026-10-25.1"
REQUIRED_TOOLS = ("prepare_product", "submit_product", "get_product_submission")
MODEL = "gpt-6.1-sol"


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def request_hash(args):
    """Same normalized payload/defaults as the server, independent of transport keys."""
    return digest(
        {
            "mode": args.get("mode"),
            "record": args.get("record"),
            "body": args.get("body_wikitext", ""),
            "full": args.get("full_wikitext", ""),
            "draft": args.get("draft_id", ""),
            "sources": args.get("source_review"),
            "reviews": args.get("reviews"),
            "related": args.get("related"),
            "photo_filename": args.get("representative_image_filename", ""),
        }
    )


FATAL = re.compile(
    r"workspace.{0,40}(?:credit|quota)|(?:credit|quota).{0,40}(?:exhaust|insufficient|deplet)"
    r"|usage limit|rate limit|insufficient_quota|not authenticated|unauthorized"
    r"|authentication (?:failed|required)|invalid.{0,10}(?:token|api.key)|token.{0,10}expired",
    re.I,
)
FINAL_SCHEMA = {
    "type": "object",
    "properties": {
        "outcome": {"type": "string"},
        "reason": {"type": "string"},
        "photo_status": {"type": "string"},
    },
    "required": ["outcome", "reason", "photo_status"],
    "additionalProperties": False,
}


def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def key_for(product):
    raw = json.dumps([str(product[k]).strip().casefold() for k in IDENTITY])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def read_products(path: Path, *, seed=False, categories=(), limit=None, offset=0):
    if offset < 0 or (limit is not None and limit < 1):
        raise ValueError("offset >= 0 and limit >= 1 required")
    if seed:
        from seed import load_seed

        products = load_seed(path)["products"]
    else:
        products = json.loads(path.read_text(encoding="utf-8"))["products"]
    selected, seen = [], set()
    for product in products:
        if not isinstance(product, dict) or not all(
            isinstance(product.get(k), str) and product[k].strip() for k in IDENTITY
        ):
            raise ValueError("Each product requires category, manufacturer and model")
        if categories and product["category"] not in categories:
            continue
        key = key_for(product)
        if key not in seen:
            selected.append(product)
            seen.add(key)
    return selected[offset : None if limit is None else offset + limit]


def tool_payload(item):
    result = item.get("result") or {}
    if not isinstance(result, dict) or result.get("isError"):
        return None
    value = result.get("structuredContent")
    if isinstance(value, dict):
        return value
    for content in result.get("content", []):
        if content.get("type") == "text":
            try:
                value = json.loads(content["text"])
            except (ValueError, KeyError):
                continue
            if isinstance(value, dict):
                return value
    return None


def fatal_reason(event):
    item = event.get("item", {})
    payload = tool_payload(item) if item.get("type") == "mcp_tool_call" else None
    is_error = (
        bool(
            isinstance(payload, dict)
            and (payload.get("error") or payload.get("error_code"))
        )
        or event.get("type") in {"error", "turn.failed"}
        or (
            item.get("type") in {"error", "mcp_tool_call"}
            and (
                item.get("status") == "failed"
                or (item.get("result") or {}).get("isError")
            )
        )
    )
    if is_error:
        text = json.dumps(event, ensure_ascii=False)
        if FATAL.search(text):
            return text[:1600]
    return None


def publication_evidence(payload, binding):
    """Only a server receipt for the prepared product/account/wiki/mode can count."""
    if not isinstance(payload, dict) or not binding:
        return None
    receipt = payload.get("receipt")
    if not isinstance(receipt, dict) or any(
        receipt.get(k) != v for k, v in binding.items()
    ):
        return None
    if (
        payload.get("error")
        or payload.get("error_code")
        or payload.get("outcome") in {"in_progress", "failed", "blocked"}
    ):
        return None
    revision = receipt.get("revision_id")
    if (
        binding.get("mode") == "publish"
        and payload.get("published") is True
        and type(revision) is int
        and revision > 0
    ):
        return {"revision_id": revision, "already": payload.get("already", False)}
    return None


class InvocationTimeout(TimeoutError):
    pass


class CodexEngine:
    def __init__(
        self,
        workspace: Path,
        executable="codex",
        *,
        local_timeout=30,
        preflight_timeout=180,
        product_timeout=1800,
        idle_timeout=300,
        term_timeout=10,
        kill_timeout=5,
    ):
        self.workspace = workspace
        self.executable = executable
        self.local_timeout = local_timeout
        self.preflight_timeout = preflight_timeout
        self.product_timeout = product_timeout
        self.idle_timeout = idle_timeout
        self.term_timeout = term_timeout
        self.kill_timeout = kill_timeout
        self.cancel = threading.Event()
        self.processes = set()
        self.process_lock = threading.Lock()

    def _terminate(self, process):
        # Always signal the group: a child may outlive its parent and retain stdout.
        for signum, timeout in (
            (signal.SIGTERM, self.term_timeout),
            (signal.SIGKILL, self.kill_timeout),
        ):
            try:
                os.killpg(process.pid, signum)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                continue
            if signum == signal.SIGTERM:
                # Reap descendants even when the group leader already exited.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            return

    def shutdown(self):
        self.cancel.set()
        with self.process_lock:
            processes = list(self.processes)
        for process in processes:
            self._terminate(process)

    def _local(self, arguments):
        process = subprocess.Popen(
            [self.executable, *arguments],
            cwd=self.workspace,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=self.local_timeout)
        except BaseException:
            self._terminate(process)
            raise
        return subprocess.CompletedProcess(
            process.args, process.returncode, stdout, stderr
        )

    def local_preflight(self):
        # These commands expose only status/config metadata, never credentials.
        login = self._local(["login", "status"])
        status = login.stdout + login.stderr
        if login.returncode or "api key" in status.casefold():
            raise ValueError("Codex ChatGPT login required: run codex login normally")
        config = self._local(["mcp", "get", "sffwiki", "--json"])
        if config.returncode:
            raise ValueError(
                "sffwiki MCP unavailable: configure normal OAuth connection"
            )
        value = json.loads(config.stdout)
        if value.get("enabled") is False:
            raise ValueError("sffwiki MCP is disabled")
        return {"codex_login": "chatgpt", "sffwiki_configured": True}

    def invoke(
        self, directory, prompt, session_id, on_event, *, preflight=False, deadline=None
    ):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "prompt.txt").write_text(prompt, encoding="utf-8")
        atomic_json(directory / "final-schema.json", FINAL_SCHEMA)
        command = [self.executable, "--search", "exec", "--model", MODEL]
        if session_id:
            command += ["resume", session_id]
        else:
            command += ["--approve-for-me"]
        command += [
            "--json",
            "--output-schema",
            str(directory / "final-schema.json"),
            "-o",
            str(directory / "final.json"),
            "-",
        ]
        atomic_json(directory / "command.json", command)
        with (
            (directory / "stderr.txt").open("w", encoding="utf-8") as errors,
            (directory / "events.jsonl").open("w", encoding="utf-8") as events,
        ):
            if not preflight and deadline is not None and time.monotonic() >= deadline:
                atomic_json(
                    directory / "interruption.json",
                    {"reason": "product_deadline", "write_outcome": "unknown"},
                )
                raise InvocationTimeout("product_deadline")
            process = subprocess.Popen(
                command,
                cwd=self.workspace,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                encoding="utf-8",
                start_new_session=True,
            )
            with self.process_lock:
                self.processes.add(process)
            start = last_output = time.monotonic()
            budget = self.preflight_timeout if preflight else self.product_timeout
            if not preflight and deadline is not None:
                budget = min(budget, max(0, deadline - start))
            selector = selectors.DefaultSelector()
            buffer = b""

            unsynced_events = False
            durable_events = set()
            # A small finite drain can preserve a queued receipt without allowing
            # stdout volume or slow durable callbacks to renew the deadline.
            drain_deadline = start + budget + 0.05

            def sync_events():
                nonlocal unsynced_events
                if unsynced_events:
                    events.flush()
                    os.fsync(events.fileno())
                    unsynced_events = False

            def record_block(block):
                nonlocal unsynced_events
                if not block:
                    return
                # Write a whole read block once. Non-JSON chatter and ordinary
                # model progress must not cause one synchronous disk barrier per line.
                events.write(block.decode("utf-8", errors="replace"))
                unsynced_events = True
                for line in block.split(b"\n"):
                    if time.monotonic() > drain_deadline:
                        break
                    if not line.lstrip().startswith(b"{"):
                        continue
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        continue
                    if not isinstance(event, dict):
                        continue
                    item = event.get("item") or {}
                    important = (
                        event.get("type") in {"thread.started", "error", "turn.failed"}
                        or item.get("type") == "mcp_tool_call"
                    )
                    if important:
                        identity = hashlib.sha256(line).digest()
                        if identity in durable_events:
                            continue
                        # The actual server event must be durable before its
                        # callback can release a hold or persist a success checkpoint.
                        sync_events()
                        if len(durable_events) >= 4096:
                            durable_events.clear()
                        durable_events.add(identity)
                    on_event(event)

            def consume(chunk):
                nonlocal buffer, last_output
                if chunk:
                    last_output = time.monotonic()
                    buffer += chunk
                    complete, separator, tail = buffer.rpartition(b"\n")
                    if separator:
                        record_block(complete + separator)
                        buffer = tail

            try:
                # Nonblocking stdin avoids an unresponsive child blocking prompt delivery.
                os.set_blocking(process.stdin.fileno(), False)
                os.set_blocking(process.stdout.fileno(), False)
                remaining = prompt.encode("utf-8")
                selector.register(process.stdout, selectors.EVENT_READ)
                selector.register(process.stdin, selectors.EVENT_WRITE)
                while selector.get_map():
                    now = time.monotonic()
                    reason = (
                        "cancelled"
                        if self.cancel.is_set()
                        else "wall_deadline"
                        if now - start >= budget
                        else "idle_deadline"
                        if now - last_output >= self.idle_timeout
                        else None
                    )
                    if reason:
                        # One nonblocking read and a finite time budget, rather
                        # than draining a pipe that a noisy child keeps refilling.
                        if time.monotonic() <= drain_deadline:
                            try:
                                chunk = os.read(process.stdout.fileno(), 65536)
                            except BlockingIOError:
                                chunk = b""
                            consume(chunk)
                        if buffer:
                            record_block(buffer)
                            buffer = b""
                        atomic_json(
                            directory / "interruption.json",
                            {"reason": reason, "write_outcome": "unknown"},
                        )
                        raise InvocationTimeout(reason)
                    wait_for = max(
                        0,
                        min(
                            0.1,
                            budget - (now - start),
                            self.idle_timeout - (now - last_output),
                        ),
                    )
                    for key, _ in selector.select(timeout=wait_for):
                        if key.fileobj is process.stdin:
                            try:
                                sent = os.write(
                                    process.stdin.fileno(), remaining[:65536]
                                )
                                remaining = remaining[sent:]
                            except BrokenPipeError:
                                remaining = b""
                            if not remaining:
                                selector.unregister(process.stdin)
                                process.stdin.close()
                            continue
                        try:
                            chunk = os.read(process.stdout.fileno(), 65536)
                        except BlockingIOError:
                            continue
                        if not chunk:
                            selector.unregister(process.stdout)
                            continue
                        consume(chunk)
                if buffer:
                    record_block(buffer)
                wait_for = max(
                    0.01,
                    min(
                        budget - (time.monotonic() - start),
                        self.idle_timeout - (time.monotonic() - last_output),
                    ),
                )
                try:
                    code = process.wait(timeout=wait_for)
                except subprocess.TimeoutExpired as exc:
                    raise InvocationTimeout("child_exit_deadline") from exc
            except BaseException as exc:
                if not (directory / "interruption.json").exists():
                    atomic_json(
                        directory / "interruption.json",
                        {"reason": type(exc).__name__, "write_outcome": "unknown"},
                    )
                self._terminate(process)
                raise
            finally:
                try:
                    # One final barrier preserves ordinary output too; its count is
                    # independent of the number of noisy lines that arrived.
                    sync_events()
                finally:
                    selector.close()
                    process.stdout.close()
                    if not process.stdin.closed:
                        process.stdin.close()
                    with self.process_lock:
                        self.processes.discard(process)
        return code


class CollectionRunner:
    def __init__(self, run_dir, workspace, engine=None, workers=3):
        if not 1 <= workers <= 8:
            raise ValueError("workers must be between 1 and 8")
        self.root = Path(run_dir).resolve()
        self.workspace = Path(workspace).resolve()
        self.engine = engine or CodexEngine(self.workspace)
        self.workers = workers
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.state = None

    def save(self):
        atomic_json(self.root / "checkpoint.json", self.state)

    def setup(
        self, products=None, mode=None, resume=False, context=None, run_contract=None
    ):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "runner.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("This run is already active") from exc
            return self._setup(products, mode, resume, context, run_contract)

    def _setup(self, products, mode, resume, context, run_contract):
        checkpoint = self.root / "checkpoint.json"
        if checkpoint.exists():
            if not resume:
                raise ValueError("Run exists; use --resume (never replace its state)")
            self.state = json.loads(checkpoint.read_text())
            if self.state.get("model", MODEL) != MODEL:
                raise ValueError(
                    "Unsupported frozen worker model; gpt-6.1-sol required"
                )
            self.state.setdefault("model", MODEL)
            if self.state.get("mode") not in {"draft", "publish"}:
                raise ValueError(
                    "Legacy mode unknown; explicit intent migration required"
                )
            if mode and self.state["mode"] != mode:
                raise ValueError("Publication mode is immutable on resume")
            if products is not None and self.state["products"] != products:
                raise ValueError("Product inputs are immutable on resume")
            if run_contract and any(
                self.state.get(k) != run_contract.get(k)
                for k in ("mode", "run_key", "draft_backend")
            ):
                raise ValueError("Execution contract is immutable on resume")
        else:
            if resume:
                raise ValueError("No checkpoint to resume")
            if not products:
                raise ValueError("No products selected")
            jobs = {}
            for product in products:
                key = key_for(product)
                if key in jobs:
                    raise ValueError("Duplicate product assignment")
                jobs[key] = {
                    "product": product,
                    "status": "pending",
                    "attempts": 0,
                    "session_id": None,
                    "submissions": [],
                    "published": False,
                }
            self.state = {
                "version": 2,
                "draft_backend": "mediawiki",
                "run_key": f"codex-collect-{uuid.uuid4().hex}",
                "mode": mode or "publish",
                "model": MODEL,
                "products": products,
                "jobs": jobs,
                "context": context,
                "preflight": None,
                "halt_reason": None,
                **(run_contract or {}),
            }
            self.save()
        return self.state

    def _hold_path(self, key):
        return self.workspace / "outputs" / "codex-product-locks" / f"{key}.hold.json"

    def _hold(self, job):
        if not job.get("product"):
            return
        atomic_json(
            self._hold_path(key_for(job["product"])),
            {
                "run_key": self.state["run_key"],
                "run_dir": str(self.root),
                "product": job["product"],
                "binding": job.get("binding"),
                "submission_keys": job.get("submission_keys", {}),
                "unresolved_submissions": job.get("unresolved_submissions", {}),
                "write_outcome": job.get("write_outcome", "unknown"),
            },
        )

    def _clear_hold(self, job):
        path = self._hold_path(key_for(job["product"]))
        if path.exists():
            held = json.loads(path.read_text())
            if held.get("run_key") == self.state["run_key"]:
                path.unlink()

    @staticmethod
    def _delivery_id(args):
        return digest(
            {
                "preparation_id": args.get("preparation_id"),
                "idempotency_key": args.get("idempotency_key"),
                "request_hash": request_hash(args),
            }
        )

    def _ensure_deliveries(self, job):
        if "unresolved_submissions" not in job:
            # An old global 'confirmed' flag cannot attest every saved delivery.
            job["unresolved_submissions"] = {
                self._delivery_id(args): args
                for args in job.get("submission_keys", {}).values()
            }
            job["confirmed_deliveries"] = []
        job.setdefault("confirmed_deliveries", [])
        job.setdefault("submission_sequence", [])
        for args in job.get("submission_keys", {}).values():
            identity = self._delivery_id(args)
            if identity not in job["submission_sequence"]:
                job["submission_sequence"].append(identity)

    def _accept_receipt(self, job, data, preparation_id, submission_key):
        self._ensure_deliveries(job)
        binding = job.get("binding") or {}
        if binding.get("contract_version") != CONTRACT or not all(
            binding.get(k)
            for k in (
                "account_id",
                "wiki_id",
                "product_id",
                "preparation_id",
                "run_key",
                "mode",
                "publication_intent",
                "policy_hash",
                "schema_hash",
            )
        ):
            return False
        original = job.get("submission_keys", {}).get(submission_key)
        if (
            not binding
            or not original
            or original.get("preparation_id") != preparation_id
            or original.get("mode") != binding.get("mode")
        ):
            return False
        expected = dict(
            binding, idempotency_key=submission_key, request_hash=request_hash(original)
        )
        receipt = data.get("receipt")
        if (
            not isinstance(receipt, dict)
            or any(receipt.get(k) != v for k, v in expected.items())
            or data.get("error")
            or data.get("error_code")
            or data.get("outcome") in {"in_progress", "failed", "blocked"}
        ):
            return False
        if data.get("published") is True:
            revision = receipt.get("revision_id")
            if (
                binding.get("mode") != "publish"
                or type(revision) is not int
                or revision <= 0
                or (
                    "revision_id" in data
                    and (
                        type(data["revision_id"]) is not int
                        or data["revision_id"] != revision
                    )
                )
            ):
                return False
        identity = self._delivery_id(original)
        # Keep accepted submission order stable under duplicate/late response events.
        old_index = next(
            (
                index
                for index, payload in enumerate(job["submissions"])
                if all(
                    (payload.get("receipt") or {}).get(field) == receipt.get(field)
                    for field in ("preparation_id", "idempotency_key", "request_hash")
                )
            ),
            None,
        )
        if old_index is None:
            job["submissions"].append(data)
        else:
            job["submissions"][old_index] = data
        job["unresolved_submissions"].pop(identity, None)
        if identity not in job["confirmed_deliveries"]:
            job["confirmed_deliveries"].append(identity)
        if identity not in job["submission_sequence"]:
            job["submission_sequence"].append(identity)
        accepted = []
        for payload in job["submissions"]:
            saved_receipt = payload.get("receipt") or {}
            saved_args = job.get("submission_keys", {}).get(
                saved_receipt.get("idempotency_key")
            )
            if saved_args is not None:
                saved_identity = self._delivery_id(saved_args)
                if saved_identity in job["confirmed_deliveries"]:
                    accepted.append(
                        (job["submission_sequence"].index(saved_identity), payload)
                    )
        latest = max(accepted, key=lambda pair: pair[0])[1]
        latest_args = job["submission_keys"][latest["receipt"]["idempotency_key"]]
        job["receipt_binding"] = dict(
            binding,
            idempotency_key=latest_args["idempotency_key"],
            request_hash=request_hash(latest_args),
        )
        job["verified_submission"] = latest
        job["write_outcome"] = (
            "unknown" if job["unresolved_submissions"] else "confirmed"
        )
        job.pop("evidence_error", None)
        if job["unresolved_submissions"]:
            self._hold(job)
        else:
            self._clear_hold(job)
        return True

    def _event(self, job, directory, event):
        # Agent-message/progress JSON is already retained in events.jsonl. It
        # changes no durable runner state and must not rewrite/fsync checkpoint
        # for every noisy line.
        item = event.get("item") or {}
        reason = fatal_reason(event)
        if not (
            reason
            or event.get("type") == "thread.started"
            or (item.get("type") == "mcp_tool_call" and item.get("server") == "sffwiki")
        ):
            return
        with self.lock:
            if event.get("type") == "thread.started":
                job["session_id"] = event.get("thread_id")
            if reason:
                self.stop.set()
                self.state["halt_reason"] = reason
            item = event.get("item", {})
            if item.get("type") == "mcp_tool_call" and item.get("server") == "sffwiki":
                tool = item.get("tool")
                data = tool_payload(item)
                args = item.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                if not isinstance(args, dict):
                    args = {}
                completed = item.get("status") == "completed" and isinstance(data, dict)
                if tool == "get_profile" and completed:
                    account, wiki = data.get("account_id"), data.get("wiki_id")
                    if account and wiki and not data.get("error"):
                        job["profile"] = {"account_id": account, "wiki_id": wiki}
                        job["username"] = data.get("username")
                        job["profile_verified"] = True
                        job["capability_preflight"] = data.get("preflight")
                        job["tool_contract_hash"] = data.get("tool_contract_hash")
                if args.get("capability_probe") is True:
                    if completed and tool in REQUIRED_TOOLS:
                        job.setdefault("capability_probes", {})[tool] = data
                    self.save()
                    return
                if tool == "prepare_product" and completed and job.get("product"):
                    profile = (self.state.get("preflight") or {}).get("profile") or {}
                    product_id = data.get("product_id") or (
                        data.get("product") or {}
                    ).get("product_id")
                    binding = dict(
                        profile,
                        product_id=product_id,
                        preparation_id=data.get("preparation_id"),
                        run_key=self.state["run_key"],
                        mode=self.state["mode"],
                        publication_intent=self.state["mode"],
                        contract_version=data.get("contract_version"),
                        policy_hash=data.get("policy_hash"),
                        schema_hash=data.get("schema_hash"),
                    )
                    if self.state.get("draft_backend"):
                        binding["draft_backend"] = self.state["draft_backend"]
                    valid = (
                        profile
                        and product_id
                        and binding["preparation_id"]
                        and binding["contract_version"] == CONTRACT
                        and all(binding.get(k) for k in ("policy_hash", "schema_hash"))
                        and isinstance(data.get("product"), dict)
                        and all(
                            str(data["product"].get(k, "")).strip().casefold()
                            == str(job["product"].get(k, "")).strip().casefold()
                            for k in IDENTITY
                        )
                        and all(args.get(k) == job["product"].get(k) for k in IDENTITY)
                        and args.get("run_key") == binding["run_key"]
                        and args.get("publication_intent") == binding["mode"]
                        and (
                            not self.state.get("draft_backend")
                            or args.get("draft_backend")
                            == self.state["draft_backend"]
                            == data.get("draft_backend")
                        )
                        and all(
                            data.get(k) == binding[k]
                            for k in (
                                "account_id",
                                "wiki_id",
                                "run_key",
                                "publication_intent",
                            )
                        )
                    )
                    atomic_json(directory / "preparation.json", data)
                    if valid and (not job.get("binding") or job["binding"] == binding):
                        job["binding"] = binding
                        job["preparation_id"] = binding["preparation_id"]
                    else:
                        job["evidence_error"] = (
                            "Preparation does not match assigned product/account/wiki/mode/run/contract"
                        )
                if tool in {"submit_product", "get_product_submission"}:
                    submission_key = args.get("idempotency_key")
                    if tool == "submit_product" and args:
                        atomic_json(directory / "submission-input.json", args)
                        # A start event durably marks this exact delivery as uncertain.
                        self._ensure_deliveries(job)
                        delivery = self._delivery_id(args)
                        if delivery not in job["submission_sequence"]:
                            job["submission_sequence"].append(delivery)
                        if delivery not in job["confirmed_deliveries"]:
                            job["unresolved_submissions"][delivery] = args
                        job["write_outcome"] = (
                            "unknown" if job["unresolved_submissions"] else "confirmed"
                        )
                        existing = job.setdefault("submission_keys", {}).get(
                            submission_key
                        )
                        if existing is not None and existing != args:
                            job["evidence_error"] = (
                                "Changed payload for frozen submission key"
                            )
                        else:
                            job["submission_keys"][submission_key] = args
                        self._hold(job)
                    if completed:
                        atomic_json(directory / "submission-result.json", data)
                        original = job.get("submission_keys", {}).get(submission_key)
                        request_matches = tool != "submit_product" or args == original
                        accepted = request_matches and self._accept_receipt(
                            job, data, args.get("preparation_id"), submission_key
                        )
                        if not accepted:
                            job["evidence_error"] = (
                                "Submission receipt does not match prepared assignment and request; read get_product_submission"
                            )
                            job["needs_reconciliation"] = True
                        else:
                            job["needs_reconciliation"] = bool(
                                job["unresolved_submissions"]
                            )
                if tool == "get_collection_dataset" and completed:
                    atomic_json(directory / "dataset.json", data)
            self.save()

    def preflight(self):
        local = self.engine.local_preflight()
        probe = {"session_id": None, "submissions": []}
        directory = self.root / "preflight" / str(uuid.uuid4())
        contract = {
            "mode": self.state["mode"],
            "draft_backend": self.state.get("draft_backend") or "legacy",
        }
        prompt = (
            f"PREFLIGHT_CONTRACT={json.dumps(contract)}\n"
            "Preflight only. Do not modify repository or wiki data. Call the connected "
            "sffwiki get_profile with client_tools equal to the SFFWiki names ACTUALLY exposed "
            "by this host session, plus the mode/draft_backend above. Never copy the server tools "
            "list as client inventory. If preflight.ready is false, stop and report its errors. "
            "Then actually call prepare_product, submit_product and get_product_submission with "
            "capability_probe=true. These probes perform no storage or publication. For prepare "
            "use empty category/manufacturer/model/run_key and publication_intent=mode; for the "
            "other two use empty preparation_id/idempotency_key and mode=mode. Every probe must "
            "use draft_backend above. No non-probe prepare/submit, research, schedules or agents. "
            "Return JSON outcome 'ready' only after all probes succeed with the same account, "
            "wiki, tool_contract_hash, mode and backend; otherwise 'blocked', concrete reason, "
            "photo_status='not_applicable'."
        )
        code = self.engine.invoke(
            directory,
            prompt,
            None,
            lambda e: self._event(probe, directory, e),
            preflight=True,
        )
        final = self._final(directory)
        preflight = probe.get("capability_preflight") or {}
        probes = probe.get("capability_probes") or {}
        expected = {
            **(probe.get("profile") or {}),
            **contract,
            "tool_contract_hash": probe.get("tool_contract_hash"),
            "capability_probe": True,
            "mutated": False,
            "outcome": "ready",
        }
        verified = (
            preflight.get("ready") is True
            and isinstance(expected["tool_contract_hash"], str)
            and len(expected["tool_contract_hash"]) == 64
            and all(
                preflight.get(k) == expected[k]
                for k in (
                    "account_id",
                    "wiki_id",
                    "mode",
                    "draft_backend",
                    "tool_contract_hash",
                )
            )
            and all(
                probes.get(tool, {}).get("tool") == tool
                and all(probes[tool].get(k) == v for k, v in expected.items())
                for tool in REQUIRED_TOOLS
            )
        )
        if (
            code
            or not probe.get("profile_verified")
            or not verified
            or final.get("outcome") != "ready"
        ):
            self.state["halt_reason"] = self.state["halt_reason"] or (
                f"Preflight failed (exit={code}; errors={preflight.get('error_codes', [])}): "
                f"{final.get('reason') or 'tool_definition_mismatch: actual capability probes required; refresh definitions/reconnect SFFWiki'}"
            )
            self.stop.set()
            self.save()
            return False
        previous_profile = (self.state.get("preflight") or {}).get("profile")
        expected_account, expected_wiki = (
            self.state.get("account"),
            self.state.get("wiki"),
        )
        if (
            expected_account
            and expected_account
            not in {probe.get("username"), probe["profile"]["account_id"]}
        ) or (
            expected_wiki
            and hashlib.sha256(expected_wiki.rstrip("/").encode()).hexdigest()[:24]
            != probe["profile"]["wiki_id"]
        ):
            self.state["halt_reason"] = (
                "Handoff account/wiki does not match the connected profile"
            )
            self.stop.set()
            self.save()
            return False
        if previous_profile and previous_profile != probe["profile"]:
            self.state["halt_reason"] = "Immutable account/wiki changed on resume"
            self.stop.set()
            self.save()
            return False
        self.state["preflight"] = local | {
            "wiki_profile_verified": True,
            "profile": probe["profile"],
            "capability_probes_verified": True,
            "tool_contract_hash": expected["tool_contract_hash"],
            **contract,
        }
        self.save()
        return True

    @staticmethod
    def _final(directory):
        try:
            value = json.loads((directory / "final.json").read_text())
            if isinstance(value, dict) and all(
                isinstance(value.get(k), str) for k in FINAL_SCHEMA["required"]
            ):
                return value
        except (OSError, ValueError):
            pass
        return {}

    def _new_prompt(self, key, job):
        product_dir = self.root / "products" / key
        return f"""Use the shared SFFWiki document skill and connected sffwiki MCP only.
Process exactly ONE product: {json.dumps(job['product'], ensure_ascii=False)}.
Run key: {self.state['run_key']}; immutable publication intent/mode: {self.state['mode']}.
Verify get_profile matches frozen profile {json.dumps((self.state.get("preflight") or {}).get("profile"))}.
Call prepare_product with publication_intent={self.state['mode']}, draft_backend={self.state.get('draft_backend', 'legacy')} and the SAME run_key.
The mediawiki backend saves a PUBLIC shared draft in namespace 초안. Preserve existing private drafts.
Required contract {CONTRACT}. Resolve identity and keep its returned product_id.
Research manufacturer, retailers/distributors, comparisons, technical reviews, databases
and relevant community evidence as applicable from the start. An official URL is a hint,
not an exclusive requirement. No SFF suitability or gallery relationship is required.
Write useful model-specific sourced prose (overview, features, compatibility, evaluations
where supported), preserving valid existing text. Unknown optional data stays unknown;
core identity/conflicts block only this product. Use existing private drafts and enrich or
publish them; revalidation alone is not completion. Do not create invented model variants.
Try hard to add/reuse ONE matching representative photo using server rights workflow;
verify actual document inclusion. Missing photo must not block publication: record a photo
follow-up with actual failed URLs/reasons; do not retry identical unavailable sources.
Before any submit, persist full research Record/body/source/photo evidence and EXACT
submit_product arguments to {product_dir}/research.json and submission-input.json.
Save research incrementally, especially before long optional image searches. Local files
must remain inside this product directory. Do not edit code, deploy, schedule, use other
agents or touch another product. Never read auth tokens, browser cookies or API keys.
Submission key for the first unchanged payload: {self.state['run_key']}-{key}-v1.
Use mode={self.state['mode']} on submit. If a matching photo is available, pass the
verified wiki filename as representative_image_filename. Persist all IDs and responses.
After submit, read get_collection_dataset for this product if available; persist its
returned data to dataset.json. Verify published=true and actual positive revision_id
before reporting publication; separately report unchanged/revalidated/draft-only outcome.
A process interruption can leave a remote write completed: first inspect saved local
submission-input/result and remote checkpoints and recover the SAME preparation/key/
payload. Never create another draft or publication to resolve an unknown write outcome.
This job's existing CLI session: {job.get('session_id')}.
Previous job checkpoint: {json.dumps(job, ensure_ascii=False)}.
Additional prior-run context path (read only if useful): {self.state.get('context')}.
If a receipt is absent, underspecified or mismatches the frozen preparation/request,
call read-only get_product_submission with that SAME preparation_id/idempotency_key.
Never repeat submit_product or change preparation to resolve uncertain evidence.
Return only final JSON with outcome, reason, photo_status. No prose claiming success
without actual server evidence. Once this product finishes or is blocked, stop.
"""

    def prompt(self, key, job):
        if "prompt" not in job:
            job["prompt"] = self._new_prompt(key, job)
            job["prompt_version"] = PROMPT_VERSION
            job["prompt_sha256"] = hashlib.sha256(job["prompt"].encode()).hexdigest()
            self.save()
        if hashlib.sha256(job["prompt"].encode()).hexdigest() != job.get(
            "prompt_sha256"
        ):
            raise ValueError("Frozen prompt hash mismatch")
        if job.get("recover_only"):
            return (
                "RECOVERY ONLY: perform read tools only. Do not prepare, submit, upload, publish, "
                "or otherwise write. Call get_product_submission for each EXACT saved preparation_id "
                "and idempotency_key below. Never repeat a write to resolve uncertainty. "
                "Absent/underspecified/mismatching evidence must remain blocked. Return final JSON "
                "with outcome, reason, photo_status. Frozen intent and checkpoints: "
                + json.dumps(
                    {
                        "mode": self.state["mode"],
                        "binding": job.get("binding"),
                        "submission_keys": job.get("submission_keys", {}),
                        "unresolved_submissions": job.get("unresolved_submissions", {}),
                    },
                    ensure_ascii=False,
                )
            )
        return job["prompt"]

    def _finish(self, job, final=None, code=None):
        """All counters derive from the same single accepted, bound server result."""
        if final is not None:
            job["final"] = final
        final = job.get("final") or {}
        if code is not None:
            job["exit_code"] = code
        latest = job.get("verified_submission") or {}
        unresolved = bool(job.get("unresolved_submissions"))
        evidence = publication_evidence(latest, job.get("receipt_binding"))
        if unresolved or job.get("write_outcome") == "unknown":
            job["published"] = False
            job.pop("revision_id", None)
            job.update(
                status="unknown",
                reason="Remote write outcome uncertain; read-only reconciliation required",
            )
        elif evidence:
            job.update(published=True, revision_id=evidence["revision_id"])
            job["status"] = "already_published" if evidence["already"] else "published"
        elif latest.get("outcome") == "draft_reported":
            job.update(status="draft_only", reason="No confirmed publication revision")
        elif self.stop.is_set():
            job["status"] = "interrupted"
        elif code or not final:
            job.update(
                status="unknown",
                reason="CLI failure or malformed final; read-only reconciliation required",
            )
        elif final.get("outcome") in {"blocked", "failed"}:
            job.update(status="blocked", reason=final.get("reason", ""))
        else:
            job.update(
                status="unknown", reason="Final text has no server completion evidence"
            )
        counted = {} if unresolved else latest
        photo = counted.get("photo") or {}
        job["photo_status"] = final.get("photo_status", "unconfirmed")
        job["photo_verified"] = (
            photo.get("included") is True and photo.get("verified") is True
        )
        job["data_saved"] = counted.get("data_saved") is True
        job["content_action"] = counted.get("content_action", "unconfirmed")
        job["photo_pending"] = bool(photo) and not job["photo_verified"]
        if job["status"] in {"unknown", "interrupted"}:
            self._hold(job)
        self.save()

    def work(self, key):
        # One attempt budget covers both research/submission and automatic read recovery.
        deadline = time.monotonic() + getattr(self.engine, "product_timeout", 1800)
        job = self.state["jobs"][key]
        product_dir = self.root / "products" / key
        product_dir.mkdir(parents=True, exist_ok=True)
        atomic_json(product_dir / "input.json", job["product"])
        # This lock prevents separate local run dirs assigning the same product.
        locks = self.workspace / "outputs" / "codex-product-locks"
        locks.mkdir(parents=True, exist_ok=True)
        with (locks / f"{key}.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                with self.lock:
                    job.update(
                        status="blocked", reason="Product active in another local run"
                    )
                    self.save()
                return
            with self.lock:
                if self.stop.is_set():
                    return
                hold_path = self._hold_path(key)
                if hold_path.exists():
                    held = json.loads(hold_path.read_text())
                    if held.get("run_key") != self.state["run_key"]:
                        job.update(
                            status="blocked",
                            reason="Uncertain prior run holds this product; reconcile original run",
                            held_run_dir=held.get("run_dir"),
                        )
                        self.save()
                        return
                # Do not launch a new session if a previous process might have written.
                if job["status"] != "pending" and not job.get("session_id"):
                    job.update(
                        status="unknown",
                        reason="Missing session; inspect events/checkpoints before recovery",
                    )
                    self._hold(job)
                    self.save()
                    return
                job["recover_only"] = job["status"] != "pending"
                job["attempts"] += 1
                job["status"] = "running"
                # Durable across hard runner exits and separate run directories.
                self._hold(job)
                self.save()
            directory = product_dir / f"attempt-{job['attempts']}"
            try:
                with self.lock:
                    prompt = self.prompt(key, job)
                code = self.engine.invoke(
                    directory,
                    prompt,
                    job.get("session_id"),
                    lambda e: self._event(job, directory, e),
                    deadline=deadline,
                )
                if (
                    job.get("needs_reconciliation")
                    and job.get("session_id")
                    and not self.stop.is_set()
                ):
                    reconciliation = product_dir / f"reconciliation-{job['attempts']}"
                    if time.monotonic() >= deadline:
                        raise InvocationTimeout("product_deadline")
                    with self.lock:
                        job["recover_only"] = True
                        recovery_prompt = self.prompt(key, job)
                    code = self.engine.invoke(
                        reconciliation,
                        recovery_prompt,
                        job["session_id"],
                        lambda e: self._event(job, reconciliation, e),
                        deadline=deadline,
                    )
                    directory = reconciliation
                final = self._final(directory)
                stderr = directory / "stderr.txt"
                stderr_error = stderr.read_text() if code and stderr.exists() else ""
                final_error = (
                    final.get("reason", "")
                    if final.get("outcome") in {"failed", "blocked"}
                    else ""
                )
                fatal = (
                    stderr_error
                    if FATAL.search(stderr_error)
                    else final_error
                    if FATAL.search(final_error)
                    else None
                )
                if fatal:
                    with self.lock:
                        self.stop.set()
                        self.state["halt_reason"] = fatal[-1600:]
                with self.lock:
                    self._finish(job, final, code)
            except Exception as exc:
                with self.lock:
                    job["reason"] = f"{type(exc).__name__}: {exc}"
                    if job.get("write_outcome") != "confirmed":
                        job["write_outcome"] = "unknown"
                    # Preserve a verified result even if the child hangs after sending it.
                    self._finish(job, code=1)

    def _audit_checkpoint(self):
        # Older versions could mark unrelated results as completed. Re-evaluate
        # persisted proof before skipping jobs or exposing report counters.
        for job in self.state["jobs"].values():
            if job.get("status") not in {
                "published",
                "already_published",
                "draft_only",
            }:
                continue
            self._ensure_deliveries(job)
            results = list(job.get("submissions", []))
            if (
                job.get("verified_submission")
                and job["verified_submission"] not in results
            ):
                results.append(job["verified_submission"])
            accepted = False
            for data in results:
                receipt = data.get("receipt") or {}
                accepted = (
                    self._accept_receipt(
                        job,
                        data,
                        receipt.get("preparation_id"),
                        receipt.get("idempotency_key"),
                    )
                    or accepted
                )
            if not accepted or job["unresolved_submissions"]:
                job.update(
                    status="unknown",
                    published=False,
                    data_saved=False,
                    photo_verified=False,
                    photo_pending=False,
                    content_action="unconfirmed",
                    write_outcome="unknown",
                    needs_reconciliation=True,
                    reason="Legacy completion lacks bound server evidence",
                )
                job.pop("verified_submission", None)
                job.pop("revision_id", None)
                self._hold(job)
        self.save()

    def run(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "runner.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("This run is already active") from exc
            self.state = json.loads((self.root / "checkpoint.json").read_text())
            self._audit_checkpoint()
            self.stop.clear()
            self.state["halt_reason"] = None
            try:
                ready = self.preflight()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.state["halt_reason"] = (
                    f"Preflight failed: {type(exc).__name__}: {exc}"
                )
                self.stop.set()
                self.save()
                ready = False
            if not ready:
                return self.report()
            # Bounded outstanding futures: a fatal error prevents NEW dispatch.
            candidates = iter(
                key
                for key, job in self.state["jobs"].items()
                if job["status"] in {"pending", "running", "interrupted", "unknown"}
            )
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.workers)
            try:
                active = set()
                while True:
                    while len(active) < self.workers and not self.stop.is_set():
                        key = next(candidates, None)
                        if key is None:
                            break
                        active.add(pool.submit(self.work, key))
                    if not active:
                        break
                    try:
                        done, active = concurrent.futures.wait(
                            active,
                            timeout=0.2,
                            return_when=concurrent.futures.FIRST_COMPLETED,
                        )
                    except BaseException:
                        self.stop.set()
                        if hasattr(self.engine, "shutdown"):
                            self.engine.shutdown()
                        self.state["halt_reason"] = (
                            "Runner interrupted; remote write outcomes require reconciliation"
                        )
                        self.save()
                        raise
                    for future in done:
                        future.result()
            except BaseException:
                self.stop.set()
                if hasattr(self.engine, "shutdown"):
                    self.engine.shutdown()
                self.state["halt_reason"] = (
                    "Runner interrupted; remote writes require reconciliation"
                )
                self.save()
                raise
            finally:
                pool.shutdown(wait=True, cancel_futures=True)
            return self.report()

    def report(self):
        jobs = list(self.state["jobs"].values())
        counts = {}
        for job in jobs:
            counts[job["status"]] = counts.get(job["status"], 0) + 1
        report = {
            "run_key": self.state["run_key"],
            "mode": self.state["mode"],
            "model": self.state.get("model", MODEL),
            "counts": counts,
            "halt_reason": self.state["halt_reason"],
            "published_with_revision": sum(j["status"] == "published" for j in jobs),
            "already_published": sum(j["status"] == "already_published" for j in jobs),
            "photo_inclusion_verified": sum(
                j.get("photo_verified", False) for j in jobs
            ),
            "photo_pending": sum(j.get("photo_pending", False) for j in jobs),
            "data_saved": sum(j.get("data_saved", False) for j in jobs),
            "content_actions": {
                action: sum(j.get("content_action") == action for j in jobs)
                for action in ("created", "enriched", "unchanged")
            },
            "jobs": [
                {k: v for k, v in job.items() if k != "submissions"} for job in jobs
            ],
        }
        atomic_json(self.root / "report.json", report)
        return report


def main():
    from execution_contract import from_manifest

    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="export_work products JSON")
    source.add_argument("--seed", type=Path, help="Existing XLSX seed")
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument(
        "--workspace", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--mode", choices=["publish", "draft"])
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--checkpoint-context", type=Path, help="Read-only prior batch evidence"
    )
    args = parser.parse_args()
    try:
        products = None
        path = args.input or args.seed
        if path:
            products = read_products(
                path,
                seed=bool(args.seed),
                categories=args.category,
                limit=args.limit,
                offset=args.offset,
            )
        elif not args.resume:
            raise ValueError("--input or --seed is required for a new run")
        manifest = json.loads(args.input.read_text()) if args.input else {}
        if not args.resume and args.mode is None and not manifest.get("mode"):
            raise ValueError("--mode draft|publish is required for a new run")
        runner = CollectionRunner(args.run_dir, args.workspace, workers=args.workers)
        selected_mode = args.mode or manifest.get("mode")
        run_contract = (
            {
                **from_manifest(
                    manifest, selected_mode, "codex-collect-" + uuid.uuid4().hex
                ),
                **{k: manifest[k] for k in ("account", "wiki") if manifest.get(k)},
            }
            if args.input and not args.resume
            else None
        )
        runner.setup(
            products,
            selected_mode,
            args.resume,
            str(args.checkpoint_context.resolve()) if args.checkpoint_context else None,
            run_contract=run_contract,
        )
        report = runner.run()
        print(
            json.dumps(
                {k: v for k, v in report.items() if k != "jobs"},
                ensure_ascii=False,
                indent=2,
            )
        )
        if report["halt_reason"] or any(
            k in report["counts"]
            for k in ("unknown", "blocked", "interrupted", "running", "pending")
        ):
            return 2
        if report["mode"] != "draft" and report["counts"].get("draft_only"):
            return 2
        return 0
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
