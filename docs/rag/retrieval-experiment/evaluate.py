"""Compare frozen retrieval questions, with resumable per-question results."""

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from sffwiki_rag.dense import dense_search, fuse, rerank
from sffwiki_rag.query import find, openai_key


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, delete=False
    ) as temporary:
        json.dump(value, temporary, ensure_ascii=False, indent=2)
        temporary.write("\n")
        name = temporary.name
    os.replace(name, path)


def main():
    root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=root / "outputs/rag/index.sqlite")
    parser.add_argument(
        "--vectors", type=Path, default=root / "outputs/rag/vectors.sqlite"
    )
    parser.add_argument(
        "--cases", type=Path, default=Path(__file__).with_name("cases.json")
    )
    parser.add_argument(
        "--output", type=Path, default=root / "outputs/rag/retrieval-evaluation.json"
    )
    parser.add_argument(
        "--env-file", type=Path, default=root / "outputs/rag/provider.env"
    )
    parser.add_argument("--rerank", action="store_true")
    args = parser.parse_args()
    load_dotenv(args.env_file)
    key = openai_key()
    if not key:
        parser.error("OpenAI credential missing")
    cases = json.loads(args.cases.read_text())
    if len({case["id"] for case in cases}) != len(cases):
        parser.error("case IDs must be unique")
    with closing(
        sqlite3.connect(args.index.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        version = db.execute("SELECT version FROM manifest").fetchone()[0]
        code = [
            root / "backend/sffwiki_rag" / file
            for file in ("query.py", "dense.py", "provider.py")
        ]
        code.append(Path(__file__))
        settings = {
            "index_version": version,
            "cases_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
            "code_sha256": hashlib.sha256(
                b"".join(file.read_bytes() for file in code)
            ).hexdigest(),
            "vector_sha256": hashlib.sha256(args.vectors.read_bytes()).hexdigest(),
            "rerank": args.rerank,
            "chat_model": os.environ.get("RAG_LLM_MODEL", "gpt-6-luna"),
        }
        previous = {}
        if args.output.exists():
            try:
                stored = json.loads(args.output.read_text())
                if stored.get("settings") == settings:
                    previous = {r["id"]: r for r in stored["cases"] if "error" not in r}
            except (ValueError, KeyError, TypeError):
                pass
        output = {"settings": settings, "cases": []}
        for case in cases:
            if case["id"] in previous:
                output["cases"].append(previous[case["id"]])
                continue
            result = {**case, "trace": [], "methods": {}}
            started = time.perf_counter()
            try:
                lexical = [row["id"] for row in find(db, case["question"], limit=20)]
                dense = dense_search(
                    args.vectors, version, case["question"], key, trace=result["trace"]
                )
                methods = {
                    "lexical": lexical,
                    "dense": dense,
                    "hybrid": fuse(lexical, dense, limit=20),
                }
                if args.rerank:
                    for name, ids in (
                        ("lexical_rerank", lexical),
                        ("hybrid_rerank", fuse(lexical, dense, limit=40)),
                    ):
                        candidates = [
                            db.execute(
                                "SELECT * FROM evidence WHERE id=?", (id,)
                            ).fetchone()
                            for id in ids
                        ]
                        methods[name] = rerank(
                            case["question"], candidates, key, result["trace"]
                        )
                gold = set(
                    case["gold_revisions"]
                    if "gold_revisions" in case
                    else [case["gold_revision"]]
                )
                for name, ids in methods.items():
                    rows = [
                        dict(
                            db.execute(
                                "SELECT id,title,revision,locator FROM evidence WHERE id=?",
                                (id,),
                            ).fetchone()
                        )
                        for id in ids
                    ]
                    rank = next(
                        (
                            rank
                            for rank, row in enumerate(rows, 1)
                            if row["revision"] in gold
                        ),
                        None,
                    )
                    result["methods"][name] = {
                        "rows": rows,
                        "hit_at_5": rank is not None and rank <= 5,
                        "reciprocal_rank_at_5": 1 / rank
                        if rank is not None and rank <= 5
                        else 0,
                    }
            except Exception as exc:
                result["error"] = type(exc).__name__
            result["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
            output["cases"].append(result)
            save(args.output, output)
        save(args.output, output)
        print(
            json.dumps(
                {
                    "output": str(args.output),
                    "cases": len(output["cases"]),
                    "errors": sum("error" in r for r in output["cases"]),
                    "reused_cases": len(previous),
                }
            )
        )

        if any("error" in item for item in output["cases"]):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
