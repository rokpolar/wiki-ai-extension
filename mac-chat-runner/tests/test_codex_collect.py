"""Real scheduler with deterministic fake CLI transport; no external model calls."""

import fcntl
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "codex_collect", ROOT / "codex_collect.py"
)
collect = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collect)


def tool(name, payload, arguments=None):
    return {
        "type": "item.completed",
        "item": {
            "type": "mcp_tool_call",
            "server": "sffwiki",
            "tool": name,
            "status": "completed",
            "arguments": arguments or {},
            "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
        },
    }


class FakeEngine:
    def __init__(
        self, *, credit=False, malformed=False, draft=False, no_revision=False
    ):
        self.credit = credit
        self.malformed = malformed
        self.draft = draft
        self.no_revision = no_revision
        self.calls = []
        self.lock = threading.Lock()
        self.active = self.max_active = 0
        self.barrier = threading.Barrier(3) if credit else None

    def local_preflight(self):
        return {"codex_login": "chatgpt"}

    def invoke(
        self, directory, prompt, session_id, on_event, *, preflight=False, deadline=None
    ):
        directory.mkdir(parents=True, exist_ok=True)
        if preflight:
            contract = json.loads(prompt.split("\n", 1)[0].split("=", 1)[1])
            identity = {"account_id": "account-1", "wiki_id": "https://wiki.test"}
            checked = {**identity, **contract, "tool_contract_hash": "a" * 64}
            on_event(
                tool(
                    "get_profile",
                    {
                        "username": "TestUser",
                        "account_id": "account-1",
                        "wiki_id": "https://wiki.test",
                        "tool_contract_hash": "a" * 64,
                        "preflight": {**checked, "ready": True},
                    },
                )
            )
            for name in collect.REQUIRED_TOOLS:
                on_event(
                    tool(
                        name,
                        {
                            **checked,
                            "tool": name,
                            "capability_probe": True,
                            "mutated": False,
                            "outcome": "ready",
                        },
                        {"capability_probe": True},
                    )
                )
            collect.atomic_json(
                directory / "final.json",
                {
                    "outcome": "ready",
                    "reason": "",
                    "photo_status": "not_applicable",
                },
            )
            return 0
        with self.lock:
            index = len(self.calls)
            self.calls.append((directory, prompt, session_id))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        on_event(
            {"type": "thread.started", "thread_id": session_id or f"session-{index}"}
        )
        try:
            if self.credit:
                self.barrier.wait(timeout=2)
                if index == 0:
                    on_event(
                        {"type": "error", "message": "Workspace credits exhausted"}
                    )
                    return 1
                time.sleep(0.08)
            else:
                time.sleep(0.02)
            if prompt.startswith("RECOVERY ONLY"):
                collect.atomic_json(
                    directory / "final.json",
                    {
                        "outcome": "blocked",
                        "reason": "Unknown write requires inspection",
                        "photo_status": "pending",
                    },
                )
                return 0
            product = json.loads(
                re.search(r"Process exactly ONE product: (.+)\.", prompt)[1]
            )
            run_key, mode = re.search(
                r"Run key: ([^;]+); immutable publication intent/mode: (\w+)", prompt
            ).groups()
            preparation = {
                "product_id": f"product-{index}",
                "preparation_id": f"prep-{index}",
                "account_id": "account-1",
                "wiki_id": "https://wiki.test",
                "run_key": run_key,
                "publication_intent": mode,
                "draft_backend": re.search(r"draft_backend=(\w+)", prompt)[1],
                "product": {**product, "product_id": f"product-{index}"},
                "contract_version": collect.CONTRACT,
                "policy_hash": "policy-hash",
                "schema_hash": "schema-hash",
            }
            on_event(
                tool(
                    "prepare_product",
                    preparation,
                    {
                        **product,
                        "run_key": run_key,
                        "publication_intent": mode,
                        "draft_backend": preparation["draft_backend"],
                    },
                )
            )
            submission_args = {
                "preparation_id": preparation["preparation_id"],
                "idempotency_key": "exact-key",
                "mode": mode,
            }
            receipt = {
                **{k: v for k, v in preparation.items() if k != "product"},
                "request_hash": collect.request_hash(submission_args),
                "mode": mode,
                "idempotency_key": "exact-key",
                "revision_id": None if self.no_revision or self.draft else index + 1,
            }
            payload = {
                "receipt": receipt,
                "product_id": f"product-{index}",
                "draft_id": f"draft-{index}",
                "content_action": "created",
                "data_saved": True,
                "photo": {"included": True, "verified": True, "filename": "real.jpg"},
            }
            if self.draft:
                payload["outcome"] = "draft_reported"
            else:
                payload.update(
                    published=True, revision_id=None if self.no_revision else index + 1
                )
            on_event(tool("submit_product", payload, submission_args))
            if self.malformed:
                (directory / "final.json").write_text("I published everything!")
            else:
                collect.atomic_json(
                    directory / "final.json",
                    {
                        "outcome": "published",
                        "reason": "",
                        "photo_status": "included",
                    },
                )
            return 0
        finally:
            with self.lock:
                self.active -= 1


class MultipleDeliveries(FakeEngine):
    """An old confirmed response must not settle a newer uncertain delivery."""

    def __init__(self, *, recover_second=False):
        super().__init__()
        self.recover_second = recover_second
        self.recoveries = 0

    def invoke(self, directory, prompt, session_id, on_event, **kwargs):
        if prompt.startswith("RECOVERY ONLY"):
            self.recoveries += 1
            directory.mkdir(parents=True, exist_ok=True)
            self.recovery_prompt = prompt
            on_event(
                tool(
                    "get_product_submission",
                    self.first_result,
                    {
                        k: self.first_args[k]
                        for k in ("preparation_id", "idempotency_key")
                    },
                )
            )
            if self.recover_second:
                on_event(
                    tool(
                        "get_product_submission",
                        self.second_result,
                        {
                            k: self.second_args[k]
                            for k in ("preparation_id", "idempotency_key")
                        },
                    )
                )
                # Out-of-order A after B must preserve B's photo/content counters.
                on_event(
                    tool(
                        "get_product_submission",
                        self.first_result,
                        {
                            k: self.first_args[k]
                            for k in ("preparation_id", "idempotency_key")
                        },
                    )
                )
            collect.atomic_json(
                directory / "final.json",
                {"outcome": "published", "reason": "", "photo_status": "included"},
            )
            return 0

        def split(event):
            on_event(event)
            if event.get("item", {}).get("tool") != "submit_product" or event.get(
                "item", {}
            ).get("arguments", {}).get("capability_probe"):
                return
            self.first_result = collect.tool_payload(event["item"])
            self.first_args = event["item"]["arguments"]
            self.second_args = {
                **self.first_args,
                "idempotency_key": "second-key",
                "body_wikitext": "enriched body",
            }
            self.second_result = {
                **self.first_result,
                "revision_id": 2,
                "receipt": {
                    **self.first_result["receipt"],
                    "revision_id": 2,
                    "idempotency_key": "second-key",
                    "request_hash": collect.request_hash(self.second_args),
                },
                "content_action": "enriched",
                "photo": {"included": False, "verified": True},
            }
            started = tool("submit_product", {}, self.second_args)
            started["type"] = "item.started"
            started["item"]["status"] = "in_progress"
            on_event(started)
            on_event(event)  # Duplicate completion of A, after B's write began.

        return super().invoke(directory, prompt, session_id, split, **kwargs)


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)
        self.run_dir = self.workspace / "run"
        self.products = [
            {"category": "cpu", "manufacturer": "AMD", "model": f"CPU {i}"}
            for i in range(8)
        ]

    def runner(self, engine, **kwargs):
        return collect.CollectionRunner(self.run_dir, self.workspace, engine, **kwargs)

    def test_bounded_disjoint_parallel_assignment_and_real_revision_counts(self):
        engine = FakeEngine()
        runner = self.runner(engine)
        runner.setup(self.products)
        report = runner.run()
        self.assertEqual(engine.max_active, 3)
        self.assertEqual(len(engine.calls), 8)
        self.assertEqual(report["published_with_revision"], 8)
        self.assertEqual(report["photo_inclusion_verified"], 8)
        self.assertEqual(report["data_saved"], 8)
        self.assertEqual(report["content_actions"]["created"], 8)
        self.assertEqual(len({x[0].parent.name for x in engine.calls}), 8)
        self.assertTrue(
            all("publication intent/mode: publish" in x[1] for x in engine.calls)
        )
        for directory, _, _ in engine.calls:
            self.assertTrue((directory / "submission-input.json").exists())

    def test_credit_stop_keeps_inflight_evidence_and_resumes_same_session_only(self):
        engine = FakeEngine(credit=True)
        runner = self.runner(engine)
        runner.setup(self.products)
        report = runner.run()
        self.assertEqual(len(engine.calls), 3)  # no queued new subprocess after fatal
        self.assertEqual(report["published_with_revision"], 2)
        self.assertIn("Workspace", report["halt_reason"])
        interrupted = [
            j for j in runner.state["jobs"].values() if j["status"] == "interrupted"
        ]
        self.assertEqual(len(interrupted), 1)
        session = interrupted[0]["session_id"]
        next_engine = FakeEngine()
        resumed = self.runner(next_engine)
        resumed.setup(resume=True)
        done = resumed.run()
        self.assertEqual(len(next_engine.calls), 6)
        self.assertEqual(sum(call[2] == session for call in next_engine.calls), 1)
        self.assertEqual(done["published_with_revision"], 7)
        self.assertEqual(done["counts"]["blocked"], 1)
        self.assertEqual(resumed.state["mode"], "publish")

    def test_resume_cannot_change_intent_or_original_product_input(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products, mode="draft")
        for mode, products in (("publish", None), (None, self.products[:1])):
            with self.assertRaises(ValueError):
                self.runner(FakeEngine()).setup(products, mode=mode, resume=True)

    def test_draft_and_revisionless_claims_are_not_publication(self):
        for engine, expected in (
            (FakeEngine(draft=True), "draft_only"),
            (FakeEngine(no_revision=True), "unknown"),
        ):
            with self.subTest(expected=expected):
                runner = self.runner(engine)
                # isolated state per scenario
                runner.root = self.workspace / expected
                runner.setup(self.products[:1])
                report = runner.run()
                self.assertEqual(report["published_with_revision"], 0)
                self.assertEqual(report["counts"], {expected: 1})

    def test_malformed_final_is_unknown_unless_server_publication_is_proven(self):
        runner = self.runner(FakeEngine(malformed=True, no_revision=True))
        runner.setup(self.products[:1])
        self.assertEqual(runner.run()["counts"], {"unknown": 1})
        # The durable real revision survives a model formatting error.
        engine = FakeEngine(malformed=True)
        runner = self.runner(engine)
        runner.setup(resume=True)
        self.assertEqual(runner.run()["published_with_revision"], 0)
        self.assertEqual(engine.calls[0][2], "session-0")
        self.assertTrue(engine.calls[0][1].startswith("RECOVERY ONLY"))

    def test_no_session_unknown_outcome_is_not_relaunched(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products[:1])
        job = next(iter(runner.state["jobs"].values()))
        job["status"] = "running"
        runner.save()
        report = runner.run()
        self.assertEqual(len(runner.engine.calls), 0)
        self.assertEqual(report["counts"], {"unknown": 1})

    def test_preflight_failure_never_dispatches_product(self):
        class Broken(FakeEngine):
            def invoke(self, directory, prompt, session_id, on_event, **kwargs):
                directory.mkdir(parents=True, exist_ok=True)
                on_event({"type": "error", "message": "not authenticated"})
                return 1

        runner = self.runner(Broken())
        runner.setup(self.products)
        report = runner.run()
        self.assertEqual(report["counts"], {"pending": 8})
        self.assertIn("not authenticated", report["halt_reason"])
        self.assertFalse(runner.engine.calls)

    def test_preflight_requires_actual_matching_probes_even_when_model_says_ready(self):
        for fault in ("missing", "mode", "tool_contract_hash", "account_id"):
            with self.subTest(fault=fault):

                class InvalidProbe(FakeEngine):
                    def invoke(
                        inner, directory, prompt, session_id, on_event, **kwargs
                    ):
                        def corrupt(event):
                            item = event.get("item", {})
                            if (
                                kwargs.get("preflight")
                                and item.get("tool") == "submit_product"
                            ):
                                if fault == "missing":
                                    return
                                payload = collect.tool_payload(item)
                                payload[fault] = "other"
                                event = tool(item["tool"], payload, item["arguments"])
                            on_event(event)

                        return super().invoke(
                            directory, prompt, session_id, corrupt, **kwargs
                        )

                runner = self.runner(InvalidProbe())
                runner.root = self.workspace / fault
                runner.setup(self.products[:1])
                report = runner.run()
                self.assertEqual(report["counts"], {"pending": 1})
                self.assertFalse(runner.engine.calls)
                self.assertIn("tool_definition_mismatch", report["halt_reason"])

    def test_server_auth_failure_detected_but_source_text_is_not_an_error(self):
        bad = {
            "type": "item.completed",
            "item": {
                "type": "mcp_tool_call",
                "status": "completed",
                "result": {"isError": True, "content": [{"text": "Unauthorized"}]},
            },
        }
        self.assertIn("Unauthorized", collect.fatal_reason(bad))
        self.assertIsNone(
            collect.fatal_reason(
                tool(
                    "fetch_product_source",
                    {
                        "text": "This webpage discusses workspace credits exhausted",
                    },
                )
            )
        )

    def test_cli_transport_persists_stream_and_resumes_explicit_session(self):
        executable = self.workspace / "fake-codex"
        executable.write_text(
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "if args[:2] == ['login', 'status']:\n"
            " print('Logged in using ChatGPT'); sys.exit(0)\n"
            "if args[:3] == ['mcp', 'get', 'sffwiki']:\n"
            " print(json.dumps({'enabled': True})); sys.exit(0)\n"
            "prompt = sys.stdin.read()\n"
            "output = pathlib.Path(args[args.index('-o') + 1])\n"
            "output.with_name('received-prompt').write_text(prompt)\n"
            "print(json.dumps({'type':'thread.started','thread_id':'saved-session'}), flush=True)\n"
            "output.write_text(json.dumps({'outcome':'blocked','reason':'test','photo_status':'pending'}))\n"
        )
        executable.chmod(0o700)
        engine = collect.CodexEngine(self.workspace, str(executable))
        self.assertTrue(engine.local_preflight()["sffwiki_configured"])
        seen = []
        directory = self.workspace / "attempt"
        self.assertEqual(
            engine.invoke(directory, "exact prompt", "saved-session", seen.append), 0
        )
        command = json.loads((directory / "command.json").read_text())
        self.assertIn("resume", command)
        self.assertIn("saved-session", command)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", command)
        self.assertEqual((directory / "received-prompt").read_text(), "exact prompt")
        self.assertEqual(seen[0]["thread_id"], "saved-session")
        self.assertEqual(json.loads((directory / "events.jsonl").read_text()), seen[0])

    def test_active_run_cannot_be_overwritten(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products)
        before = (self.run_dir / "checkpoint.json").read_bytes()
        with (self.run_dir / "runner.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "already active"):
                self.runner(FakeEngine()).setup(resume=True)
        self.assertEqual((self.run_dir / "checkpoint.json").read_bytes(), before)

    def test_selection_deduplicates_preserves_model_specific_data(self):
        path = self.workspace / "products.json"
        product = self.products[0] | {"source_urls": ["https://shop.example/cpu"]}
        path.write_text(json.dumps({"products": [product, product, self.products[1]]}))
        selected = collect.read_products(path, categories=["cpu"], offset=0, limit=1)
        self.assertEqual(selected, [product])
        with self.assertRaises(ValueError):
            collect.read_products(path, limit=0)

    def test_receipts_from_other_assignments_and_unprepared_calls_are_rejected(self):
        for field in (
            "product_id",
            "preparation_id",
            "idempotency_key",
            "run_key",
            "mode",
            "account_id",
            "wiki_id",
            "publication_intent",
            "request_hash",
            "policy_hash",
            "schema_hash",
            "contract_version",
        ):
            with self.subTest(field=field):

                class Wrong(FakeEngine):
                    def invoke(
                        inner, directory, prompt, session_id, on_event, **kwargs
                    ):
                        def corrupt(event):
                            item = event.get("item", {})
                            if item.get("tool") == "submit_product" and not item.get(
                                "arguments", {}
                            ).get("capability_probe"):
                                payload = collect.tool_payload(item)
                                payload["receipt"][field] = "other"
                                event = tool(
                                    "submit_product", payload, item["arguments"]
                                )
                            on_event(event)

                        return super(Wrong, inner).invoke(
                            directory, prompt, session_id, corrupt, **kwargs
                        )

                runner = self.runner(Wrong())
                runner.root = self.workspace / field
                runner.workspace = runner.root
                runner.setup(self.products[:1])
                self.assertEqual(runner.run()["published_with_revision"], 0)
                self.assertIn(
                    "receipt",
                    next(iter(runner.state["jobs"].values()))["evidence_error"],
                )

    def test_resume_refuses_changed_profile_before_dispatch(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products[:1])
        runner.run()

        class Changed(FakeEngine):
            def invoke(inner, directory, prompt, session_id, on_event, **kwargs):
                def change(event):
                    if event.get("item", {}).get("tool") == "get_profile":
                        payload = collect.tool_payload(event["item"])
                        payload["account_id"] = payload["preflight"]["account_id"] = (
                            "other"
                        )
                        event = tool(
                            "get_profile",
                            payload,
                        )
                    elif (
                        event.get("item", {})
                        .get("arguments", {})
                        .get("capability_probe")
                    ):
                        payload = collect.tool_payload(event["item"])
                        payload["account_id"] = "other"
                        event = tool(
                            event["item"]["tool"], payload, event["item"]["arguments"]
                        )
                    on_event(event)

                return super(Changed, inner).invoke(
                    directory, prompt, session_id, change, **kwargs
                )

        resumed = self.runner(Changed())
        resumed.setup(resume=True)
        self.assertIn("account/wiki", resumed.run()["halt_reason"])
        self.assertEqual(resumed.engine.calls, [])

    def test_child_partial_stdout_and_term_ignoring_descendant_are_bounded(self):
        executable = self.workspace / "hung-codex"
        executable.write_text(
            f"#!{sys.executable}\n" + "import os, signal, subprocess, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "child=subprocess.Popen([sys.executable, '-c', 'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)'])\n"
            "print('partial', end='', flush=True)\n"
            "time.sleep(60)\n"
        )
        executable.chmod(0o700)
        engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            product_timeout=0.4,
            idle_timeout=0.2,
            term_timeout=0.1,
            kill_timeout=0.1,
        )
        started = time.monotonic()
        directory = self.workspace / "hung"
        with self.assertRaises(collect.InvocationTimeout):
            engine.invoke(directory, "prompt", None, lambda event: None)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(
            json.loads((directory / "interruption.json").read_text())["write_outcome"],
            "unknown",
        )
        self.assertFalse(engine.processes)

    def test_local_preflight_commands_have_finite_deadline(self):
        executable = self.workspace / "hung-local"
        executable.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(60)\n")
        executable.chmod(0o700)
        engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            local_timeout=0.1,
            term_timeout=0.1,
            kill_timeout=0.1,
        )
        import subprocess

        with self.assertRaises(subprocess.TimeoutExpired):
            engine.local_preflight()

    def test_uncertain_delivery_holds_product_across_separate_run_directories(self):
        class Lost(FakeEngine):
            def invoke(inner, directory, prompt, session_id, on_event, **kwargs):
                def lose(event):
                    if event.get("item", {}).get(
                        "tool"
                    ) == "submit_product" and not event.get("item", {}).get(
                        "arguments", {}
                    ).get("capability_probe"):
                        item = dict(event["item"], status="in_progress", result={})
                        on_event({"type": "item.started", "item": item})
                        raise collect.InvocationTimeout("response_lost")
                    on_event(event)

                return super(Lost, inner).invoke(
                    directory, prompt, session_id, lose, **kwargs
                )

        runner = self.runner(Lost())
        runner.setup(self.products[:1])
        self.assertEqual(runner.run()["counts"], {"unknown": 1})
        other = self.runner(FakeEngine())
        other.root = self.workspace / "different-run"
        other.setup(self.products[:1])
        self.assertEqual(other.run()["counts"], {"blocked": 1})
        self.assertEqual(other.engine.calls, [])
        held = json.loads(
            runner._hold_path(collect.key_for(self.products[0])).read_text()
        )
        self.assertEqual(held["run_key"], runner.state["run_key"])
        self.assertEqual(list(held["submission_keys"]), ["exact-key"])

    def test_recovery_read_restores_exact_receipt_without_any_submit_replay(self):
        class Recover(FakeEngine):
            def invoke(inner, directory, prompt, session_id, on_event, **kwargs):
                if prompt.startswith("RECOVERY ONLY"):
                    inner.recovery_prompt = prompt
                    directory.mkdir(parents=True, exist_ok=True)
                    on_event(
                        tool(
                            "get_product_submission",
                            inner.original,
                            {
                                "preparation_id": inner.args["preparation_id"],
                                "idempotency_key": inner.args["idempotency_key"],
                            },
                        )
                    )
                    collect.atomic_json(
                        directory / "final.json",
                        {
                            "outcome": "published",
                            "reason": "",
                            "photo_status": "included",
                        },
                    )
                    return 0

                def underspecify(event):
                    if event.get("item", {}).get(
                        "tool"
                    ) == "submit_product" and not event.get("item", {}).get(
                        "arguments", {}
                    ).get("capability_probe"):
                        inner.original = collect.tool_payload(event["item"])
                        inner.args = event["item"]["arguments"]
                        old = {
                            k: v for k, v in inner.original.items() if k != "receipt"
                        }
                        on_event(tool("submit_product", old, inner.args))
                        return
                    on_event(event)

                return super(Recover, inner).invoke(
                    directory, prompt, session_id, underspecify, **kwargs
                )

        runner = self.runner(Recover())
        runner.setup(self.products[:1])
        report = runner.run()
        self.assertEqual(report["published_with_revision"], 1)
        self.assertEqual(report["data_saved"], 1)
        self.assertEqual(report["photo_inclusion_verified"], 1)
        self.assertEqual(len(runner.engine.calls), 1)
        self.assertIn("get_product_submission", runner.engine.recovery_prompt)
        self.assertFalse(runner._hold_path(collect.key_for(self.products[0])).exists())

    def test_duplicate_completion_event_is_counted_once(self):
        class Duplicate(FakeEngine):
            def invoke(inner, directory, prompt, session_id, on_event, **kwargs):
                def duplicate(event):
                    on_event(event)
                    if event.get("item", {}).get(
                        "tool"
                    ) == "submit_product" and not event.get("item", {}).get(
                        "arguments", {}
                    ).get("capability_probe"):
                        on_event(event)

                return super(Duplicate, inner).invoke(
                    directory, prompt, session_id, duplicate, **kwargs
                )

        runner = self.runner(Duplicate())
        runner.setup(self.products[:1])
        report = runner.run()
        self.assertEqual(report["published_with_revision"], 1)
        self.assertEqual(report["photo_inclusion_verified"], 1)
        self.assertEqual(
            len(next(iter(runner.state["jobs"].values()))["submissions"]), 1
        )

    def test_invalid_revisions_cannot_inflate_any_verified_counter(self):
        for revision in (True, False, 0, -1, "1", 1.0):
            with self.subTest(revision=revision):

                class Invalid(FakeEngine):
                    def invoke(
                        inner, directory, prompt, session_id, on_event, **kwargs
                    ):
                        def invalid(event):
                            if event.get("item", {}).get(
                                "tool"
                            ) == "submit_product" and not event.get("item", {}).get(
                                "arguments", {}
                            ).get("capability_probe"):
                                payload = collect.tool_payload(event["item"])
                                payload["revision_id"] = payload["receipt"][
                                    "revision_id"
                                ] = revision
                                event = tool(
                                    "submit_product",
                                    payload,
                                    event["item"]["arguments"],
                                )
                            on_event(event)

                        return super(Invalid, inner).invoke(
                            directory, prompt, session_id, invalid, **kwargs
                        )

                runner = self.runner(Invalid())
                runner.root = (
                    self.workspace / f"revision-{type(revision).__name__}-{revision}"
                )
                runner.workspace = runner.root
                runner.setup(self.products[:1])
                report = runner.run()
                self.assertEqual(
                    (
                        report["published_with_revision"],
                        report["photo_inclusion_verified"],
                        report["data_saved"],
                    ),
                    (0, 0, 0),
                )

    def test_draft_mode_rejects_even_self_consistent_publication_receipt(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products[:1], mode="draft")
        report = runner.run()
        self.assertEqual(report["published_with_revision"], 0)
        self.assertEqual(report["data_saved"], 0)
        self.assertEqual(report["photo_inclusion_verified"], 0)

    def test_verified_success_survives_child_timeout_after_receipt(self):
        class TimeoutAfterSuccess(FakeEngine):
            def invoke(inner, directory, prompt, session_id, on_event, **kwargs):
                code = super(TimeoutAfterSuccess, inner).invoke(
                    directory, prompt, session_id, on_event, **kwargs
                )
                if not kwargs.get("preflight"):
                    raise collect.InvocationTimeout("wall_deadline")
                return code

        runner = self.runner(TimeoutAfterSuccess())
        runner.setup(self.products[:1])
        report = runner.run()
        self.assertEqual(report["published_with_revision"], 1)
        self.assertEqual(report["data_saved"], 1)
        self.assertFalse(runner._hold_path(collect.key_for(self.products[0])).exists())

    def test_frozen_prompt_and_model_survive_runner_upgrade(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products[:1])
        runner.run()
        key, job = next(iter(runner.state["jobs"].items()))
        original = job["prompt"]
        runner._new_prompt = lambda *args: "NEW UNAPPROVED INSTRUCTIONS"
        self.assertEqual(runner.prompt(key, job), original)
        self.assertEqual(runner.state["model"], "gpt-6.1-sol")
        job["prompt"] += "changed"
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            runner.prompt(key, job)
        runner.state["model"] = "gpt-5.6-sol"
        runner.save()
        with self.assertRaisesRegex(ValueError, "worker model"):
            self.runner(FakeEngine()).setup(resume=True)

    def test_no_output_continuous_output_and_closed_stdout_hangs_are_bounded(self):
        modes = {
            "silent": "time.sleep(60)",
            "continuous": "while True: print('noise', flush=True); time.sleep(0.005)",
            "closed": "os.close(1); time.sleep(60)",
        }
        for name, body in modes.items():
            with self.subTest(name=name):
                executable = self.workspace / f"hang-{name}"
                executable.write_text(
                    f"#!{sys.executable}\nimport os,time\n" + body + "\n"
                )
                executable.chmod(0o700)
                engine = collect.CodexEngine(
                    self.workspace,
                    str(executable),
                    product_timeout=0.3,
                    idle_timeout=10 if name == "continuous" else 0.12,
                    term_timeout=0.05,
                    kill_timeout=0.05,
                )
                started = time.monotonic()
                directory = self.workspace / f"hang-output-{name}"
                with self.assertRaises(collect.InvocationTimeout):
                    engine.invoke(directory, "prompt", None, lambda event: None)
                self.assertLess(time.monotonic() - started, 1.5)
                interruption = json.loads((directory / "interruption.json").read_text())
                if name == "continuous":
                    self.assertEqual(interruption["reason"], "wall_deadline")
                self.assertFalse(engine.processes)

    def test_preflight_has_own_total_deadline(self):
        executable = self.workspace / "hang-preflight"
        executable.write_text(
            f"#!{sys.executable}\nimport time\nwhile True: print('noise',flush=True); time.sleep(0.005)\n"
        )
        executable.chmod(0o700)
        engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            preflight_timeout=0.15,
            product_timeout=10,
            idle_timeout=10,
            term_timeout=0.05,
            kill_timeout=0.05,
        )
        started = time.monotonic()
        with self.assertRaises(collect.InvocationTimeout):
            engine.invoke(
                self.workspace / "preflight-hung",
                "prompt",
                None,
                lambda event: None,
                preflight=True,
            )
        self.assertLess(time.monotonic() - started, 1)

    def test_complete_final_json_event_without_newline_is_drained(self):
        executable = self.workspace / "final-event"
        executable.write_text(
            f"#!{sys.executable}\nimport json,time\nprint(json.dumps({{'type':'thread.started','thread_id':'last-event'}}), end='',flush=True)\n"
        )
        executable.chmod(0o700)
        seen = []
        engine = collect.CodexEngine(self.workspace, str(executable))
        self.assertEqual(
            engine.invoke(self.workspace / "last", "prompt", None, seen.append), 0
        )
        self.assertEqual(seen, [{"type": "thread.started", "thread_id": "last-event"}])

    def test_legacy_completed_checkpoint_is_reconciled_and_never_blindly_counted(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products[:1])
        key, job = next(iter(runner.state["jobs"].items()))
        job.update(
            status="published",
            published=True,
            revision_id=123,
            data_saved=True,
            photo_verified=True,
            content_action="created",
            session_id="legacy-session",
            submissions=[{"published": True, "revision_id": 123}],
        )
        runner.save()
        resumed = self.runner(FakeEngine())
        resumed.setup(resume=True)
        report = resumed.run()
        self.assertEqual(report["published_with_revision"], 0)
        self.assertEqual(report["data_saved"], 0)
        self.assertEqual(report["photo_inclusion_verified"], 0)
        self.assertTrue(resumed.engine.calls[0][1].startswith("RECOVERY ONLY"))
        self.assertEqual(resumed.engine.calls[0][2], "legacy-session")
        self.assertTrue(resumed._hold_path(key).exists())

    def test_wrong_canonical_prepared_identity_and_unprepared_submission_are_rejected(
        self,
    ):
        for skip in (False, True):
            with self.subTest(skip=skip):

                class InvalidPreparation(FakeEngine):
                    def invoke(
                        inner, directory, prompt, session_id, on_event, **kwargs
                    ):
                        def invalid(event):
                            if event.get("item", {}).get(
                                "tool"
                            ) == "prepare_product" and not event.get("item", {}).get(
                                "arguments", {}
                            ).get("capability_probe"):
                                if skip:
                                    return
                                payload = collect.tool_payload(event["item"])
                                payload["product"]["model"] = "other model"
                                event = tool(
                                    "prepare_product",
                                    payload,
                                    event["item"]["arguments"],
                                )
                            on_event(event)

                        return super(InvalidPreparation, inner).invoke(
                            directory, prompt, session_id, invalid, **kwargs
                        )

                runner = self.runner(InvalidPreparation())
                runner.root = self.workspace / f"bad-preparation-{skip}"
                runner.workspace = runner.root
                runner.setup(self.products[:1])
                report = runner.run()
                self.assertEqual(report["published_with_revision"], 0)
                self.assertEqual(report["data_saved"], 0)

    def test_real_child_success_just_before_deadline_is_durable(self):
        executable = self.workspace / "success-then-hang"
        event = {
            "type": "item.completed",
            "item": {"type": "message", "text": "server event captured"},
        }
        executable.write_text(
            f"#!{sys.executable}\nimport time,json\ntime.sleep(0.15)\nprint({json.dumps(json.dumps(event))}, flush=True)\ntime.sleep(60)\n"
        )
        executable.chmod(0o700)
        engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            product_timeout=1.0,
            idle_timeout=10,
            term_timeout=0.05,
            kill_timeout=0.05,
        )
        seen = []
        directory = self.workspace / "just-before"
        with self.assertRaises(collect.InvocationTimeout):
            engine.invoke(directory, "prompt", None, seen.append)
        self.assertEqual(seen, [event])
        self.assertIn("server event captured", (directory / "events.jsonl").read_text())

    def test_confirmed_old_key_cannot_clear_new_uncertain_delivery_hold_or_counters(
        self,
    ):
        engine = MultipleDeliveries()
        runner = self.runner(engine)
        runner.setup(self.products[:1])
        report = runner.run()
        self.assertEqual(report["counts"], {"unknown": 1})
        self.assertEqual(
            (
                report["published_with_revision"],
                report["data_saved"],
                report["photo_inclusion_verified"],
            ),
            (0, 0, 0),
        )
        self.assertEqual(engine.recoveries, 1)
        self.assertIn("second-key", engine.recovery_prompt)
        job = next(iter(runner.state["jobs"].values()))
        self.assertEqual(len(job["unresolved_submissions"]), 1)
        self.assertEqual(
            next(iter(job["unresolved_submissions"].values()))["idempotency_key"],
            "second-key",
        )
        hold = runner._hold_path(collect.key_for(self.products[0]))
        self.assertTrue(hold.exists())
        self.assertEqual(
            json.loads(hold.read_text())["unresolved_submissions"],
            job["unresolved_submissions"],
        )
        other = self.runner(FakeEngine())
        other.root = self.workspace / "other-run"
        other.setup(self.products[:1])
        self.assertEqual(other.run()["counts"], {"blocked": 1})
        self.assertEqual(other.engine.calls, [])

    def test_all_keys_must_reconcile_and_late_old_response_keeps_newest_counters(self):
        engine = MultipleDeliveries(recover_second=True)
        runner = self.runner(engine)
        runner.setup(self.products[:1])
        report = runner.run()
        self.assertEqual(report["published_with_revision"], 1)
        self.assertEqual(report["data_saved"], 1)
        self.assertEqual(report["photo_inclusion_verified"], 0)
        self.assertEqual(report["content_actions"]["enriched"], 1)
        job = next(iter(runner.state["jobs"].values()))
        self.assertEqual(job["revision_id"], 2)
        self.assertEqual(job["unresolved_submissions"], {})
        self.assertEqual(len(job["submissions"]), 2)
        self.assertFalse(runner._hold_path(collect.key_for(self.products[0])).exists())

    def test_legacy_global_confirmation_cannot_hide_an_unresolved_second_key(self):
        runner = self.runner(MultipleDeliveries())
        runner.setup(self.products[:1])
        runner.run()
        job = next(iter(runner.state["jobs"].values()))
        for field in (
            "unresolved_submissions",
            "confirmed_deliveries",
            "submission_sequence",
        ):
            job.pop(field, None)
        job.update(status="published", published=True, write_outcome="confirmed")
        runner.save()
        resumed = self.runner(FakeEngine())
        resumed.setup(resume=True)
        report = resumed.run()
        self.assertEqual(report["published_with_revision"], 0)
        restored = next(iter(resumed.state["jobs"].values()))
        self.assertEqual(len(restored["unresolved_submissions"]), 1)
        self.assertEqual(
            next(iter(restored["unresolved_submissions"].values()))["idempotency_key"],
            "second-key",
        )
        self.assertTrue(resumed._hold_path(collect.key_for(self.products[0])).exists())

    def test_product_and_real_reconciliation_child_share_one_absolute_deadline(self):
        executable = self.workspace / "noisy-reconciliation"
        executable.write_text(
            f"#!{sys.executable}\nimport time\nwhile True: print('noise',flush=True); time.sleep(0.005)\n"
        )
        executable.chmod(0o700)
        real_engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            product_timeout=0.8,
            idle_timeout=10,
            term_timeout=0.05,
            kill_timeout=0.05,
        )

        class Partial(FakeEngine):
            product_timeout = 0.8

            def invoke(inner, directory, prompt, session_id, on_event, **kwargs):
                if kwargs.get("preflight"):
                    self.assertNotIn("deadline", kwargs)
                    return super(Partial, inner).invoke(
                        directory, prompt, session_id, on_event, **kwargs
                    )
                inner.deadlines = getattr(inner, "deadlines", []) + [kwargs["deadline"]]
                if prompt.startswith("RECOVERY ONLY"):
                    return real_engine.invoke(
                        directory, prompt, session_id, on_event, **kwargs
                    )
                time.sleep(0.4)

                def underspecify(event):
                    if event.get("item", {}).get(
                        "tool"
                    ) == "submit_product" and not event.get("item", {}).get(
                        "arguments", {}
                    ).get("capability_probe"):
                        payload = collect.tool_payload(event["item"])
                        payload.pop("receipt")
                        event = tool(
                            "submit_product", payload, event["item"]["arguments"]
                        )
                    on_event(event)

                return super(Partial, inner).invoke(
                    directory, prompt, session_id, underspecify, **kwargs
                )

        runner = self.runner(Partial())
        runner.setup(self.products[:1])
        started = time.monotonic()
        report = runner.run()
        elapsed = time.monotonic() - started
        self.assertEqual(runner.engine.deadlines[0], runner.engine.deadlines[1])
        self.assertGreater(elapsed, 0.75)
        self.assertLess(elapsed, 1.1)  # Two fresh budgets would take >1.2 seconds.
        self.assertEqual(report["counts"], {"unknown": 1})
        self.assertTrue(runner._hold_path(collect.key_for(self.products[0])).exists())

    def test_expired_product_deadline_does_not_start_reconciliation_process(self):
        executable = self.workspace / "must-not-start"
        marker = self.workspace / "spawned"
        executable.write_text(
            f"#!{sys.executable}\nfrom pathlib import Path\nPath({str(marker)!r}).touch()\n"
        )
        executable.chmod(0o700)
        engine = collect.CodexEngine(self.workspace, str(executable))
        with self.assertRaises(collect.InvocationTimeout):
            engine.invoke(
                self.workspace / "expired",
                "prompt",
                None,
                lambda event: None,
                deadline=time.monotonic() - 1,
            )
        self.assertFalse(marker.exists())

    def test_noisy_stdout_has_constant_sync_count_and_receipt_is_durable_before_callback(
        self,
    ):
        directory = self.workspace / "slow-event-disk"
        executable = self.workspace / "noisy-with-receipt"
        receipt_event = tool(
            "submit_product",
            {"receipt": {"revision_id": 42}},
            {"idempotency_key": "durable-key"},
        )
        receipt_line = json.dumps(receipt_event)
        progress = json.dumps(
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "progress"},
            }
        )
        executable.write_text(
            f"#!{sys.executable}\nimport sys,time\n"
            + f"print({receipt_line!r}, flush=True)\n"
            + f"sys.stdout.write(('noise\\n' * 5000) + ({progress!r} + '\\n') * 500 + ({receipt_line!r} + '\\n') * 100);sys.stdout.flush()\n"
            + "while True: print('noise',flush=True);time.sleep(0.001)\n"
        )
        executable.chmod(0o700)
        real_sync, barriers, callbacks = collect.os.fsync, [], []

        def slow_sync(fd):
            event_file = directory / "events.jsonl"
            if event_file.exists() and os.fstat(fd).st_ino == event_file.stat().st_ino:
                barriers.append(time.monotonic())
                time.sleep(0.02)  # A line-by-line barrier would add >100 seconds.
            real_sync(fd)

        def observe(event):
            if event.get("item", {}).get("tool") == "submit_product" and not event.get(
                "item", {}
            ).get("arguments", {}).get("capability_probe"):
                self.assertTrue(barriers)
                self.assertIn("durable-key", (directory / "events.jsonl").read_text())
                callbacks.append(event)

        engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            product_timeout=0.45,
            idle_timeout=10,
            term_timeout=0.05,
            kill_timeout=0.05,
        )
        started = time.monotonic()
        with patch.object(collect.os, "fsync", slow_sync):
            with self.assertRaises(collect.InvocationTimeout):
                engine.invoke(directory, "prompt", None, observe)
        self.assertLess(time.monotonic() - started, 1.1)
        self.assertEqual(callbacks, [receipt_event])
        self.assertLessEqual(len(barriers), 2)
        self.assertIn("noise", (directory / "events.jsonl").read_text())
        self.assertFalse(engine.processes)

    def test_dense_durable_events_cannot_extend_deadline_with_slow_fsync(self):
        directory = self.workspace / "bounded-durable-drain"
        executable = self.workspace / "dense-tool-events"
        executable.write_text(
            f"#!{sys.executable}\nimport json,time\n"
            + "for index in range(100): print(json.dumps({'type':'item.completed','item':{'type':'mcp_tool_call','server':'sffwiki','tool':'get_profile','id':index}}),flush=True)\n"
            + "time.sleep(2)\n"
        )
        executable.chmod(0o700)
        clock, barriers, seen = [0.0], [], []
        real_sync = collect.os.fsync

        def costly_sync(fd):
            event_file = directory / "events.jsonl"
            if event_file.exists() and os.fstat(fd).st_ino == event_file.stat().st_ino:
                barriers.append(clock[0])
                clock[0] += (
                    0.02  # Deterministic storage latency, independent of CI scheduling.
                )
            real_sync(fd)

        engine = collect.CodexEngine(
            self.workspace,
            str(executable),
            product_timeout=0.1,
            idle_timeout=10,
            term_timeout=0.05,
            kill_timeout=0.05,
        )

        def durable_callback(event):
            seen.append(event)
            # A real runner callback also fsyncs its checkpoint/hold. Charge that
            # deterministic cost even when several event lines share one log fsync.
            clock[0] += 0.02

        fake_time = SimpleNamespace(monotonic=lambda: clock[0], sleep=time.sleep)
        with patch.object(collect, "time", fake_time), patch.object(
            collect.os, "fsync", costly_sync
        ):
            with self.assertRaises(collect.InvocationTimeout):
                engine.invoke(directory, "prompt", None, durable_callback)
        self.assertGreater(len(seen), 0)
        self.assertLess(len(seen), 100)
        self.assertLessEqual(
            len(barriers), 9
        )  # 100ms budget + 50ms drain + one final sync.
        self.assertLessEqual(round(clock[0], 6), 0.18)
        self.assertFalse(engine.processes)

    def test_progress_json_does_not_rewrite_durable_checkpoint(self):
        runner = self.runner(FakeEngine())
        runner.setup(self.products[:1])
        job = next(iter(runner.state["jobs"].values()))
        directory = self.workspace / "progress"
        with patch.object(runner, "save") as saved:
            for index in range(1000):
                runner._event(
                    job,
                    directory,
                    {
                        "type": "item.completed",
                        "item": {"type": "agent_message", "text": str(index)},
                    },
                )
            saved.assert_not_called()
            runner._event(
                job,
                directory,
                {"type": "thread.started", "thread_id": "durable-session"},
            )
            saved.assert_called_once()
        self.assertEqual(job["session_id"], "durable-session")


if __name__ == "__main__":
    unittest.main()
