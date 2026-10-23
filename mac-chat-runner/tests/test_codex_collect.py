"""Real scheduler with deterministic fake CLI transport; no external model calls."""

import fcntl
import importlib.util
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("codex_collect", ROOT / "codex_collect.py")
collect = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collect)


def tool(name, payload):
    return {
        "type": "item.completed",
        "item": {
            "type": "mcp_tool_call",
            "server": "sffwiki",
            "tool": name,
            "status": "completed",
            "arguments": {"idempotency_key": "exact-key"},
            "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
        },
    }


class FakeEngine:
    def __init__(self, *, credit=False, malformed=False, draft=False, no_revision=False):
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

    def invoke(self, directory, prompt, session_id, on_event, *, preflight=False):
        directory.mkdir(parents=True, exist_ok=True)
        if preflight:
            on_event(tool("get_profile", {"username": "TestUser"}))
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
        on_event({"type": "thread.started", "thread_id": session_id or f"session-{index}"})
        try:
            if self.credit:
                self.barrier.wait(timeout=2)
                if index == 0:
                    on_event({"type": "error", "message": "Workspace credits exhausted"})
                    return 1
                time.sleep(0.08)
            else:
                time.sleep(0.02)
            payload = {
                "product_id": f"product-{index}",
                "draft_id": f"draft-{index}",
                "content_action": "created",
                "data_saved": True,
                "photo": {"included": True, "verified": True, "filename": "real.jpg"},
            }
            if self.draft:
                payload["outcome"] = "draft_reported"
            else:
                payload.update(published=True, revision_id=None if self.no_revision else index + 1)
            on_event(tool("submit_product", payload))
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


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)
        self.run_dir = self.workspace / "run"
        self.products = [
            {"category": "cpu", "manufacturer": "AMD", "model": f"CPU {i}"} for i in range(8)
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
        self.assertTrue(all("publication intent/mode: publish" in x[1] for x in engine.calls))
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
        interrupted = [j for j in runner.state["jobs"].values() if j["status"] == "interrupted"]
        self.assertEqual(len(interrupted), 1)
        session = interrupted[0]["session_id"]
        next_engine = FakeEngine()
        resumed = self.runner(next_engine)
        resumed.setup(resume=True)
        done = resumed.run()
        self.assertEqual(len(next_engine.calls), 6)
        self.assertEqual(sum(call[2] == session for call in next_engine.calls), 1)
        self.assertEqual(done["published_with_revision"], 8)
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
        self.assertEqual(runner.run()["published_with_revision"], 1)
        self.assertEqual(engine.calls[0][2], "session-0")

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
        self.assertEqual(engine.invoke(directory, "exact prompt", "saved-session", seen.append), 0)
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


if __name__ == "__main__":
    unittest.main()
