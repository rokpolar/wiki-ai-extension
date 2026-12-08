import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

root = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser()
parser.add_argument(
    "--output", type=Path, default=root / "outputs/rag/observability-replay.json"
)
args = parser.parse_args()
cases = json.loads((root / "docs/rag/holdout20/cases.json").read_text())
old = json.loads((root / "docs/rag/eval20/final.json").read_text())
tasks = [{"set": "holdout", "id": c["id"], "input": c["input"]} for c in cases] + [
    {"set": "original", "id": c["id"], "input": c["input"]} for c in old
]
tasks += [
    {"set": "extra", "id": i, "input": {k: v for k, v in c.items() if k != "criterion"}}
    for i, c in enumerate(
        json.loads((root / "docs/rag/generalization/extra-cases.json").read_text()), 1
    )
]
tasks += [
    {"set": "boundaries", "id": i, "input": {"question": c["question"]}}
    for i, c in enumerate(
        json.loads((root / "docs/rag/constraints/extra-boundaries.json").read_text()), 1
    )
]
tasks += [
    {"set": "units", "id": i, "input": {"question": c["question"]}}
    for i, c in enumerate(
        json.loads((root / "docs/rag/units/extra-units.json").read_text()), 1
    )
]


def run(c):
    start = time.monotonic()
    req = Request(
        "http://127.0.0.1:8765/v1/queries",
        data=json.dumps(c["input"]).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=180) as r:
            o = {"output": json.load(r)}
    except Exception as e:
        o = {"error": str(e)}
    return {**c, **o, "duration_s": round(time.monotonic() - start, 2)}


with ThreadPoolExecutor(max_workers=3) as p:
    rows = list(p.map(run, tasks))
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
