#!/usr/bin/env python3
"""Supervisor for the warm render worker. Standard library only.

    python3 render_queue.py --cache DIR < jobs.jsonl        one {"id", "argv": [...], "develop": [...]} per line

One worker, one job at a time. Guards: a machine-wide lock, a timeout per job, a memory limit that is watched while the
job runs, recycling after a high-water mark or a number of jobs, log-based detection of GPU failures, one retry in a
fresh process, and a result cache keyed by content. Environment: BLENDER, RIG, SFF_WORKER_CMD (tests).
"""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
import queue
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLENDER = os.environ.get("BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
RIG = Path(os.environ.get("RIG", HERE / "cycles_studio_rig_xplat.py"))
GPU_FAILURE = re.compile(r"insufficient memory|out of memory|command buffer exited|failed to (allocate|denoise)|CUDA_ERROR|OPTIX_ERROR", re.I)
GB = 1e9


def footprint(pid):
    """Bytes the OS charges to a process. On macOS this includes Metal buffers, which RSS leaves out."""
    if sys.platform == "darwin":
        info = (ctypes.c_uint64 * 64)()
        if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(pid, 2, ctypes.byref(info)) == 0:
            return info[9]  # rusage_info_v2.ri_phys_footprint: uuid (2 words), then the eighth counter
        return 0
    try:
        return int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{pid}/status").read_text())[1]) * 1024
    except (OSError, TypeError):
        return 0


def pressure():
    """macOS memory pressure: 1 normal, 2 warning, 4 critical. WindowServer stalls live in 4."""
    if sys.platform != "darwin":
        return 1
    level, size = ctypes.c_int(1), ctypes.c_size_t(4)
    ctypes.CDLL(None).sysctlbyname(b"kern.memorystatus_vm_pressure_level", ctypes.byref(level), ctypes.byref(size), None, 0)
    return level.value


class WorkerDied(Exception):
    pass


class Worker:
    def __init__(self, states):
        env = dict(os.environ)
        if states:  # without a cap Cycles takes half of the free GPU working set for path states
            env["CYCLES_CONCURRENT_STATES_MAX"] = str(states)
            env["CYCLES_CONCURRENT_STATES_BASELINE"] = str(min(states, 4194304))
        command = shlex.split(os.environ["SFF_WORKER_CMD"]) if "SFF_WORKER_CMD" in os.environ else [
            BLENDER, "-b", "--factory-startup", "-P", str(HERE / "render_worker.py"), "--", str(RIG)]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, errors="replace", env=env, start_new_session=True)
        self.replies, self.log, self.failure, self.jobs, self.peak = queue.Queue(), deque(maxlen=60), None, 0, 0
        threading.Thread(target=self._read_replies, daemon=True).start()
        threading.Thread(target=self._read_log, daemon=True).start()
        self._wait(60, None)

    def _read_replies(self):
        for line in self.process.stdout:
            if line.startswith("{"):
                self.replies.put(json.loads(line))
        self.replies.put(None)

    def _read_log(self):
        for line in self.process.stderr:
            self.log.append(line.rstrip())
            if GPU_FAILURE.search(line):
                self.failure = line.strip()[:200]

    def _wait(self, timeout, limit):
        deadline = time.monotonic() + timeout
        while True:
            try:
                reply = self.replies.get(timeout=0.25)
            except queue.Empty:
                used = footprint(self.process.pid)
                self.peak = max(self.peak, used)
                if time.monotonic() > deadline:
                    self.kill(f"timeout after {timeout:.0f} s")
                if limit and used > limit:
                    self.kill(f"memory limit: {used / GB:.1f} GB")
                if pressure() >= 4:
                    self.kill("critical system memory pressure")
                continue
            if reply is None:
                code = self.process.wait()
                raise WorkerDied(f"worker exited with {code}: {' | '.join(list(self.log)[-3:])[-300:]}")
            return reply

    def kill(self, reason):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.process.wait()
        raise WorkerDied(reason)

    def render(self, job, timeout, limit):
        self.failure, self.jobs = None, self.jobs + 1
        try:
            self.process.stdin.write(json.dumps({"op": "render", "id": job["id"], "argv": job["argv"]}) + "\n")
            self.process.stdin.flush()
        except BrokenPipeError:
            raise WorkerDied("worker is gone") from None
        reply = self._wait(timeout, limit)
        if self.failure:  # Cycles reports success after losing a command buffer; the picture is noise
            raise WorkerDied(f"GPU failure in the log: {self.failure}")
        return reply

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(10)
        except (subprocess.TimeoutExpired, OSError):
            try:
                self.kill("did not quit")
            except WorkerDied:
                pass


def file_hash(path, seen={}):
    stat = os.stat(path)
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in seen:
        with open(path, "rb") as handle:
            seen[key] = hashlib.file_digest(handle, "sha256").hexdigest()
    return seen[key]


def job_key(job):
    """Content key: rig code, developer code, options, and every file named by the options or by a manifest."""
    parts = [file_hash(RIG) if RIG.exists() else "", file_hash(HERE / "develop_stream.py"), job.get("develop", [])]
    argv = list(job["argv"])
    if "--out" in argv:
        del argv[argv.index("--out"):argv.index("--out") + 2]
    for value in argv:
        path = Path(value.split("@")[0])
        parts.append(value)
        if path.suffix in {".glb", ".gltf", ".blend", ".json"} and path.is_file():
            parts.append(file_hash(path))
            if path.suffix == ".json":
                if re.search(r'"cables"\s*:\s*"auto"', path.read_text()):
                    parts.append(os.getenv("VITE_CABLE_STUDY", "0"))
                    studio = HERE.parents[1]
                    for source in [HERE / "route-cables.mjs", studio / "package-lock.json",
                                   studio / "backend/data/sffwiki_seed.json",
                                   *sorted((studio / "src/engine").rglob("*.ts"))]:
                        parts.append(file_hash(source))
                for name in sorted(set(re.findall(r'"([^"]+\.(?:glb|gltf|blend))"', path.read_text()))):
                    parts.append(file_hash(path.parent / name))
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--timeout", type=float, default=180, help="seconds per job")
    p.add_argument("--hard-gb", type=float, default=10.5, help="kill the job above this footprint")
    p.add_argument("--recycle-gb", type=float, default=9.0, help="restart the worker after a job that peaked above this")
    p.add_argument("--max-jobs", type=int, default=50, help="restart the worker after this many jobs")
    p.add_argument("--states", type=int, default=4194304, help="path states cap; 0 lets Cycles decide")
    a = p.parse_args()
    a.cache.mkdir(parents=True, exist_ok=True)
    lock = open(Path(tempfile.gettempdir()) / "sffwiki-render-queue.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("another render queue is running on this machine")
    say = lambda **fields: print(json.dumps(fields), flush=True)
    developing, printer = [], sys.executable if "SFF_WORKER_CMD" in os.environ else str(
        next(Path(BLENDER).parents[1].glob("Resources/*/python/bin/python3*"), "python3"))

    def finish(job, target, exr, reply, started):
        """CPU half of a job; runs beside the next GPU render."""
        done = subprocess.run([printer, str(HERE / "develop_stream.py"), str(exr), str(target) + ".part.png", *job.get("develop", [])],
                              capture_output=True, text=True)
        if done.returncode:
            return say(id=job["id"], ok=False, error=done.stderr.strip()[-300:])
        os.replace(str(target) + ".part.png", target)
        exr.unlink(missing_ok=True)
        say(id=job["id"], ok=True, file=str(target), gpu_seconds=reply["seconds"], total=round(time.monotonic() - started, 2))

    worker, failed = None, 0
    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            job, started = json.loads(line), time.monotonic()
            target = a.cache / f"{job_key(job)}.png"
            if target.exists():
                os.utime(target)  # eviction by age keeps what is still asked for
                say(id=job["id"], ok=True, file=str(target), cached=True)
                continue
            out = target.with_suffix(".work.png")
            request, error = {**job, "argv": [*job["argv"], "--out", str(out)]}, None
            for attempt in range(2):
                try:
                    worker = worker or Worker(a.states)
                    reply = worker.render(request, a.timeout, a.hard_gb * GB)
                except WorkerDied as reason:
                    if worker and worker.process.poll() is None:
                        worker.close()
                    worker, error = None, str(reason)
                    say(id=job["id"], attempt=attempt, restarted=error)
                    continue
                error = None if reply["ok"] else reply["error"]  # a bad job is not retried: it would fail again
                break
            if error:
                failed += 1
                say(id=job["id"], ok=False, error=error)
            else:
                thread = threading.Thread(target=finish, args=(job, target, out.with_suffix(".exr"), reply, started))
                thread.start()
                developing = [t for t in developing if t.is_alive()] + [thread]
            if worker and (worker.peak > a.recycle_gb * GB or worker.jobs >= a.max_jobs):
                say(recycled=True, jobs=worker.jobs, peak_gb=round(worker.peak / GB, 2))
                worker.close()
                worker = None
    finally:
        if worker:
            worker.close()
        for thread in developing:
            thread.join()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
