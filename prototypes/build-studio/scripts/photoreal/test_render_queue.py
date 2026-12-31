"""Tests of the supervisor against a fake worker (no Blender, no GPU).  python3 test_render_queue.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAKE = r'''
import json, sys, time, os
from pathlib import Path
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    r = json.loads(line); a = r["argv"]; mode = a[0]; mark = Path(os.environ["MARK"])
    if mode == "hang": time.sleep(60)
    if mode == "leak": hog = bytearray(600_000_000); hog[::4096] = b"x" * len(hog[::4096]); time.sleep(60)
    if mode == "crash-once" and not mark.exists(): mark.write_text(""); os._exit(139)
    if mode == "oom-once" and not mark.exists():
        mark.write_text(""); print("Command buffer failed: Insufficient Memory", file=sys.stderr, flush=True); time.sleep(.3)
    if mode == "bad": print(json.dumps({"ok": False, "error": "socket not found", "seconds": 0}), flush=True); continue
    Path(a[a.index("--out") + 1]).with_suffix(".exr").write_text(str(os.getpid()))
    print(json.dumps({"ok": True, "seconds": 0.1}), flush=True)
'''


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name in ("render_queue.py",):
            (self.dir / name).write_text((HERE / name).read_text())
        (self.dir / "develop_stream.py").write_text("import shutil,sys; shutil.copy(sys.argv[1], sys.argv[2])")
        (self.dir / "fake.py").write_text(FAKE)

    def tearDown(self):
        self.tmp.cleanup()

    def run_jobs(self, *modes, extra=()):
        env = {**os.environ, "SFF_WORKER_CMD": f"{sys.executable} {self.dir / 'fake.py'}", "MARK": str(self.dir / "mark"), "TMPDIR": str(self.dir)}
        jobs = "\n".join(json.dumps({"id": i, "argv": m.split()}) for i, m in enumerate(modes))
        done = subprocess.run([sys.executable, str(self.dir / "render_queue.py"), "--cache", str(self.dir / "cache"), *extra],
                              input=jobs, capture_output=True, text=True, env=env, timeout=40)
        self.assertNotIn("Traceback", done.stderr)
        return done.returncode, [json.loads(x) for x in done.stdout.splitlines()]

    def results(self, rows):
        return {r["id"]: r for r in rows if "ok" in r}

    def test_worker_stays_warm_and_repeats_are_cached(self):
        code, rows = self.run_jobs("a", "b")
        r = self.results(rows)
        self.assertEqual(code, 0)
        self.assertEqual(Path(r[0]["file"]).read_text(), Path(r[1]["file"]).read_text())  # same worker process
        self.assertTrue(self.results(self.run_jobs("a")[1])[0]["cached"])

    def test_crash_and_silent_gpu_failure_are_retried_in_a_new_process(self):
        for mode in ("crash-once", "oom-once"):
            (self.dir / "mark").unlink(missing_ok=True)
            code, rows = self.run_jobs(mode)
            self.assertEqual(code, 0, rows)
            self.assertEqual(sum("restarted" in r for r in rows), 1)

    def test_timeout_kills_the_job_and_the_queue_goes_on(self):
        code, rows = self.run_jobs("hang", "a", extra=("--timeout", "1"))
        r = self.results(rows)
        self.assertEqual((code, r[0]["ok"], r[1]["ok"]), (1, False, True))

    def test_memory_limit(self):
        code, rows = self.run_jobs("leak", extra=("--hard-gb", "0.3", "--timeout", "20"))
        self.assertIn("memory limit", self.results(rows)[0]["error"])

    def test_bad_job_is_not_retried(self):
        code, rows = self.run_jobs("bad", "a")
        r = self.results(rows)
        self.assertFalse(any("restarted" in x for x in rows))
        self.assertEqual((r[0]["ok"], r[1]["ok"]), (False, True))

    def test_recycles_after_max_jobs(self):
        _, rows = self.run_jobs("a", "b", "c", extra=("--max-jobs", "2"))
        self.assertEqual(sum("recycled" in r for r in rows), 1)


if __name__ == "__main__":
    unittest.main()
