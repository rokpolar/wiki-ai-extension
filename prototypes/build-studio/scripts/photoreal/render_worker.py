"""Warm render worker: runs inside Blender, one JSON request per line on stdin, one JSON reply per line on stdout.

    blender -b --factory-startup -P render_worker.py -- RIG.py

{"op": "ping"} | {"op": "render", "argv": ["--assembly", "...", "--out", "..."]} | {"op": "quit"}

Everything else that Blender or Cycles prints goes to stderr, so the protocol cannot be corrupted. A render writes the
EXR only; develop_stream.py turns it into the PNG in another process while this one takes the next job.
"""
import importlib.util
import json
import os
import resource
import sys
import time
import traceback

replies = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)
rig_path = sys.argv[sys.argv.index("--") + 1]
spec = importlib.util.spec_from_file_location("rig", rig_path)
rig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rig)
rig.develop = lambda exr, out, args: {"exr": str(exr)}


def render(request):
    # main() reloads factory settings, which frees every datablock. Cached references from the job before would be
    # dangling pointers, so the rig's in-process asset table must not survive it.
    getattr(rig, "ASSETS", {}).clear()
    rig.T0 = time.time()
    sys.argv = ["blender", "--", *request["argv"], "--save-exr"]
    try:
        rig.main()
    except SystemExit as stop:
        if stop.code not in (None, 0):
            raise RuntimeError(f"rig stopped: {stop.code}") from None
    return {}


print(json.dumps({"ready": True, "pid": os.getpid()}), file=replies)
for line in sys.stdin:
    start, request = time.time(), {}
    try:
        request = json.loads(line)
        if request["op"] == "quit":
            break
        reply = {"ok": True, **(render(request) if request["op"] == "render" else {})}
    except Exception as error:
        traceback.print_exc()
        reply = {"ok": False, "error": f"{type(error).__name__}: {error}"[:500]}
    reply.update(id=request.get("id"), seconds=round(time.time() - start, 2), peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    print(json.dumps(reply), file=replies)
