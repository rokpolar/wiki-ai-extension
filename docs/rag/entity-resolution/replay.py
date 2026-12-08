"""Replay development questions once; preserve prior evaluation records."""

import argparse
import datetime
import hashlib
import json
import sqlite3
import tempfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[3]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write("\n")
        temporary = Path(output.name)
    temporary.replace(path)


def snapshot(index):
    paths = sorted((ROOT / "backend/sffwiki_rag").glob("*.py"))
    paths += sorted((ROOT / "backend/sffwiki_rag").glob("*.html"))
    return {
        "code": {str(path.relative_to(ROOT)): digest(path) for path in paths},
        "index_sha256": digest(index),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument(
        "--cases", type=Path, default=Path(__file__).with_name("cases.json")
    )
    parser.add_argument("--index", type=Path, default=ROOT / "outputs/rag/index.sqlite")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "outputs/rag/entity-replay.json"
    )
    parser.add_argument("--ids", nargs="+", type=int)
    args = parser.parse_args()
    output = args.output.resolve()
    archived = (ROOT / "docs/rag").resolve()
    if output.is_relative_to(archived):
        parser.error("평가 원본 폴더 대신 outputs/rag 등 새 출력 경로를 사용하세요.")
    manifest = output.with_suffix(".freeze.json")
    if output.exists() or manifest.exists():
        parser.error("기존 결과를 보존합니다. 새 --output 경로를 지정하세요.")
    cases = json.loads(args.cases.read_text())
    if args.ids:
        if not set(args.ids) <= {case["id"] for case in cases}:
            parser.error("존재하지 않는 문항 ID입니다.")
        cases = [case for case in cases if case["id"] in args.ids]
    payloads = []
    for case in cases:
        payload = case["input"]
        if set(payload) - {"question", "previous_question", "mode", "product"}:
            parser.error("input에는 API 질문 필드만 허용합니다.")
        payloads.append(payload)
    health = requests.get(args.url.rstrip("/") + "/health", timeout=10)
    health.raise_for_status()
    with sqlite3.connect(args.index.resolve().as_uri() + "?mode=ro", uri=True) as db:
        version = db.execute("SELECT version FROM manifest").fetchone()[0]
    if health.json().get("index_version") != version:
        parser.error("서버와 로컬 색인 버전이 다릅니다.")
    frozen = {
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "cases_sha256": digest(args.cases),
        "ids": [case["id"] for case in cases],
        "before": snapshot(args.index),
        "index_version": version,
        "endpoint": args.url.rstrip("/") + "/v1/queries",
        "attempts_per_case": 1,
        "note": "Disk hashes do not prove the resident server module hashes.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(manifest, frozen)
    results = []
    for case, payload in zip(cases, payloads, strict=True):
        started = time.perf_counter()
        item = {"id": case["id"], "input": payload}
        try:
            response = requests.post(frozen["endpoint"], json=payload, timeout=180)
            item.update(http_status=response.status_code, response=response.json())
        except (requests.RequestException, ValueError) as exc:
            item["error"] = type(exc).__name__
        item["wall_seconds"] = round(time.perf_counter() - started, 3)
        results.append(item)
        write_json(output, results)
        print(
            json.dumps(
                {
                    "id": item["id"],
                    "http_status": item.get("http_status"),
                    "seconds": item["wall_seconds"],
                }
            ),
            flush=True,
        )
    frozen.update(after=snapshot(args.index), responses_sha256=digest(output))
    frozen["unchanged"] = frozen["before"] == frozen["after"]
    frozen["cases_unchanged"] = digest(args.cases) == frozen["cases_sha256"]
    write_json(manifest, frozen)
    return (
        0
        if frozen["unchanged"]
        and frozen["cases_unchanged"]
        and all(
            item.get("http_status") == 200 and "error" not in item for item in results
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
