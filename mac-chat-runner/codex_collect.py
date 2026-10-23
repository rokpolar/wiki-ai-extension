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
import subprocess
import threading
import uuid
from pathlib import Path

CONTRACT = "2026-10-23.1"
IDENTITY = ("category", "manufacturer", "model")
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
        bool(isinstance(payload, dict) and (payload.get("error") or payload.get("error_code")))
        or event.get("type") in {"error", "turn.failed"}
        or (
            item.get("type") in {"error", "mcp_tool_call"}
            and (item.get("status") == "failed" or (item.get("result") or {}).get("isError"))
        )
    )
    if is_error:
        text = json.dumps(event, ensure_ascii=False)
        if FATAL.search(text):
            return text[:1600]
    return None


def publication_evidence(payload):
    """Require server published=true and a positive revision on the same result."""
    if not isinstance(payload, dict):
        return None
    publication = payload.get("publication")
    candidates = [payload]
    if isinstance(publication, dict):
        candidates.append(publication)
    for candidate in candidates:
        if candidate.get("published") is not True:
            continue
        revision = candidate.get("revision_id") or candidate.get("published_revision_id")
        if isinstance(revision, int) and not isinstance(revision, bool) and revision > 0:
            return {"revision_id": revision, "already": candidate.get("already", False)}
    return None


class CodexEngine:
    def __init__(self, workspace: Path, executable="codex"):
        self.workspace = workspace
        self.executable = executable

    def local_preflight(self):
        # These commands expose only status/config metadata, never credentials.
        login = subprocess.run(
            [self.executable, "login", "status"],
            cwd=self.workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        status = login.stdout + login.stderr
        if login.returncode or "api key" in status.casefold():
            raise ValueError("Codex ChatGPT login required: run codex login normally")
        config = subprocess.run(
            [self.executable, "mcp", "get", "sffwiki", "--json"],
            cwd=self.workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        if config.returncode:
            raise ValueError("sffwiki MCP unavailable: configure normal OAuth connection")
        value = json.loads(config.stdout)
        if value.get("enabled") is False:
            raise ValueError("sffwiki MCP is disabled")
        return {"codex_login": "chatgpt", "sffwiki_configured": True}

    def invoke(self, directory, prompt, session_id, on_event, *, preflight=False):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "prompt.txt").write_text(prompt, encoding="utf-8")
        atomic_json(directory / "final-schema.json", FINAL_SCHEMA)
        command = [self.executable, "--search", "exec"]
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
            process = subprocess.Popen(
                command,
                cwd=self.workspace,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                encoding="utf-8",
            )
            try:
                process.stdin.write(prompt)
                process.stdin.close()
            except BrokenPipeError:
                pass  # Early CLI auth/quota failures still have stdout/stderr evidence.
            try:
                with process.stdout:
                    for line in process.stdout:
                        events.write(line)
                        events.flush()
                        os.fsync(events.fileno())
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(event, dict):
                            on_event(event)
            except BaseException:
                process.terminate()
                process.wait()
                raise
            code = process.wait()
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

    def setup(self, products=None, mode=None, resume=False, context=None):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "runner.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("This run is already active") from exc
            return self._setup(products, mode, resume, context)

    def _setup(self, products, mode, resume, context):
        checkpoint = self.root / "checkpoint.json"
        if checkpoint.exists():
            if not resume:
                raise ValueError("Run exists; use --resume (never replace its state)")
            self.state = json.loads(checkpoint.read_text())
            if mode and self.state["mode"] != mode:
                raise ValueError("Publication mode is immutable on resume")
            if products is not None and self.state["products"] != products:
                raise ValueError("Product inputs are immutable on resume")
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
                "version": 1,
                "run_key": f"codex-collect-{uuid.uuid4().hex}",
                "mode": mode or "publish",
                "products": products,
                "jobs": jobs,
                "context": context,
                "preflight": None,
                "halt_reason": None,
            }
            self.save()
        return self.state

    def _event(self, job, directory, event):
        with self.lock:
            if event.get("type") == "thread.started":
                job["session_id"] = event.get("thread_id")
            reason = fatal_reason(event)
            if reason:
                self.stop.set()
                self.state["halt_reason"] = reason
            item = event.get("item", {})
            if item.get("type") == "mcp_tool_call" and item.get("server") == "sffwiki":
                # Each event file is already fsynced. Separate compact indexes aid recovery.
                tool = item.get("tool")
                if tool == "prepare_product" and item.get("status") == "completed":
                    data = tool_payload(item)
                    if data:
                        atomic_json(directory / "preparation.json", data)
                        job["preparation_id"] = data.get("preparation_id")
                if tool == "submit_product":
                    arguments = item.get("arguments")
                    if arguments:
                        atomic_json(directory / "submission-input.json", arguments)
                    data = tool_payload(item)
                    if item.get("status") == "completed" and data:
                        atomic_json(directory / "submission-result.json", data)
                        job["submissions"].append(data)
                if tool == "get_collection_dataset" and item.get("status") == "completed":
                    data = tool_payload(item)
                    if data:
                        atomic_json(directory / "dataset.json", data)
                if tool == "get_profile" and item.get("status") == "completed":
                    data = tool_payload(item)
                    if data and data.get("username") and not data.get("error"):
                        job["profile_verified"] = True
            self.save()

    def preflight(self):
        local = self.engine.local_preflight()
        probe = {"session_id": None, "submissions": []}
        directory = self.root / "preflight" / str(uuid.uuid4())
        prompt = (
            "Preflight only. Do not modify repository or wiki data. Call the connected "
            "sffwiki get_profile read tool to verify authenticated wiki access. Confirm "
            "prepare_product and submit_product are available. Do not research products, "
            "prepare, submit, publish, use schedules or other agents. Return JSON outcome "
            "'ready' only when account is authenticated and tools are available; otherwise "
            "'blocked', reason with concrete issue, photo_status='not_applicable'."
        )
        code = self.engine.invoke(
            directory,
            prompt,
            None,
            lambda e: self._event(probe, directory, e),
            preflight=True,
        )
        final = self._final(directory)
        if code or not probe.get("profile_verified") or final.get("outcome") != "ready":
            self.state["halt_reason"] = self.state["halt_reason"] or (
                f"Preflight failed (exit={code}): {final.get('reason', 'no verified MCP profile')}"
            )
            self.stop.set()
            self.save()
            return False
        self.state["preflight"] = local | {"wiki_profile_verified": True}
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

    def prompt(self, key, job):
        product_dir = self.root / "products" / key
        return f"""Use the shared SFFWiki document skill and connected sffwiki MCP only.
Process exactly ONE product: {json.dumps(job['product'], ensure_ascii=False)}.
Run key: {self.state['run_key']}; immutable publication intent/mode: {self.state['mode']}.
Call prepare_product with publication_intent={self.state['mode']} and the SAME run_key.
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
Return only final JSON with outcome, reason, photo_status. No prose claiming success
without actual server evidence. Once this product finishes or is blocked, stop.
"""

    def work(self, key):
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
                    job.update(status="blocked", reason="Product active in another local run")
                    self.save()
                return
            with self.lock:
                if self.stop.is_set():
                    return
                # Do not launch a new session if a previous process might have written.
                if job["status"] != "pending" and not job.get("session_id"):
                    job.update(
                        status="unknown",
                        reason="Missing session; inspect events/checkpoints before recovery",
                    )
                    self.save()
                    return
                job["attempts"] += 1
                job["status"] = "running"
                self.save()
            directory = product_dir / f"attempt-{job['attempts']}"
            try:
                code = self.engine.invoke(
                    directory,
                    self.prompt(key, job),
                    job.get("session_id"),
                    lambda e: self._event(job, directory, e),
                )
                final = self._final(directory)
                stderr = directory / "stderr.txt"
                stderr_error = stderr.read_text() if code and stderr.exists() else ""
                final_error = (
                    final.get("reason", "") if final.get("outcome") in {"failed", "blocked"} else ""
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
                    job["final"] = final
                    job["exit_code"] = code
                    evidence = next(
                        (
                            publication_evidence(p)
                            for p in reversed(job["submissions"])
                            if publication_evidence(p)
                        ),
                        None,
                    )
                    if evidence:
                        job.update(published=True, revision_id=evidence["revision_id"])
                        job["status"] = "already_published" if evidence["already"] else "published"
                    elif self.stop.is_set():
                        job["status"] = "interrupted"
                    elif code or not final:
                        job.update(
                            status="unknown",
                            reason="CLI failure or malformed final; resume same session",
                        )
                    elif final.get("outcome") in {"blocked", "failed"}:
                        job.update(status="blocked", reason=final["reason"])
                    elif (
                        job["submissions"]
                        and job["submissions"][-1].get("outcome") == "draft_reported"
                    ):
                        job.update(status="draft_only", reason="No confirmed publication revision")
                    else:
                        job.update(
                            status="unknown", reason="Final text has no server completion evidence"
                        )
                    job["photo_status"] = final.get("photo_status", "unconfirmed")
                    # Photo text is advisory unless backed by returned server dataset/result.
                    job["photo_verified"] = any(
                        isinstance(p.get("photo"), dict)
                        and p["photo"].get("included") is True
                        and p["photo"].get("verified") is True
                        for p in job["submissions"]
                    )
                    latest = job["submissions"][-1] if job["submissions"] else {}
                    job["data_saved"] = latest.get("data_saved") is True
                    job["content_action"] = latest.get("content_action", "unconfirmed")
                    job["photo_pending"] = bool(latest.get("photo")) and not job["photo_verified"]
                    self.save()
            except Exception as exc:
                with self.lock:
                    job.update(status="unknown", reason=f"{type(exc).__name__}: {exc}")
                    self.save()

    def run(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "runner.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("This run is already active") from exc
            self.state = json.loads((self.root / "checkpoint.json").read_text())
            self.stop.clear()
            self.state["halt_reason"] = None
            try:
                ready = self.preflight()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.state["halt_reason"] = f"Preflight failed: {type(exc).__name__}: {exc}"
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
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.workers) as pool:
                active = set()
                while True:
                    while len(active) < self.workers and not self.stop.is_set():
                        key = next(candidates, None)
                        if key is None:
                            break
                        active.add(pool.submit(self.work, key))
                    if not active:
                        break
                    done, active = concurrent.futures.wait(
                        active,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                    )
                    for future in done:
                        future.result()
            return self.report()

    def report(self):
        jobs = list(self.state["jobs"].values())
        counts = {}
        for job in jobs:
            counts[job["status"]] = counts.get(job["status"], 0) + 1
        report = {
            "run_key": self.state["run_key"],
            "mode": self.state["mode"],
            "counts": counts,
            "halt_reason": self.state["halt_reason"],
            "published_with_revision": sum(j["status"] == "published" for j in jobs),
            "already_published": sum(j["status"] == "already_published" for j in jobs),
            "photo_inclusion_verified": sum(j.get("photo_verified", False) for j in jobs),
            "photo_pending": sum(j.get("photo_pending", False) for j in jobs),
            "data_saved": sum(j.get("data_saved", False) for j in jobs),
            "content_actions": {
                action: sum(j.get("content_action") == action for j in jobs)
                for action in ("created", "enriched", "unchanged")
            },
            "jobs": [{k: v for k, v in job.items() if k != "submissions"} for job in jobs],
        }
        atomic_json(self.root / "report.json", report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="export_work products JSON")
    source.add_argument("--seed", type=Path, help="Existing XLSX seed")
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--mode", choices=["publish", "draft"])
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--checkpoint-context", type=Path, help="Read-only prior batch evidence")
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
        runner = CollectionRunner(args.run_dir, args.workspace, workers=args.workers)
        runner.setup(
            products,
            args.mode,
            args.resume,
            str(args.checkpoint_context.resolve()) if args.checkpoint_context else None,
        )
        report = runner.run()
        print(
            json.dumps(
                {k: v for k, v in report.items() if k != "jobs"}, ensure_ascii=False, indent=2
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
