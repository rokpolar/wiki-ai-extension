"""Seal and replay a fixed SFFWiki evaluation without changing the service."""

import argparse
import concurrent.futures
import hashlib
import json
import re
import sqlite3
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

from sffwiki_rag.query import find


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_new(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write("\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(root, index):
    paths = sorted((root / "backend/sffwiki_rag").rglob("*"))
    return {
        "index": digest(index),
        "package": {
            str(path.relative_to(root)): digest(path)
            for path in paths
            if path.is_file() and path.suffix in {".py", ".html", ".css", ".mjs", ".js"}
        },
    }


def development_exposure(root, evidence, products, held_out):
    doc_root = root / "docs/rag"
    observed = set()
    prior_questions = set()
    sources = {}

    def normalized(question):
        return re.sub(r"[\W_]+", "", question.casefold())

    def visit(node):
        if isinstance(node, list):
            for child in node:
                visit(child)
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            if key in {"question", "previous_question", "query", "prompt"} and isinstance(value, str):
                prior_questions.add(normalized(value))
            if key in {"revision", "gold_revision", "expected_revision"} and type(value) is int:
                if value in products:
                    observed.add(value)
            if key in {"ids", "candidate_ids", "lexical_ids", "selected_ids", "dense_ids"}:
                if isinstance(value, list) and ("action" in node or "hits" in node):
                    observed.update(
                        evidence[item]["revision"] for item in value
                        if type(item) is int and item in evidence
                    )
            visit(value)

    for path in sorted(doc_root.rglob("*.json")):
        relative = path.relative_to(doc_root)
        if relative.parts[0] == "sealed-eval":
            continue
        value = load(path)
        visit(value)
        sources[str(relative)] = digest(path)

    overlaps = set()
    for case in held_out:
        titles = [piece.casefold() for piece in case["family_title_fragments"]]
        family = {
            revision for revision, title in products.items()
            if any(piece in title.casefold() for piece in titles)
        }
        if not set(case["target_revisions"]) <= family:
            raise ValueError(f"Gold revision missing from family audit for {case['id']}")
        overlaps.update(family & observed)
    all_fragments = sorted({fragment for case in held_out for fragment in case["family_title_fragments"]})
    named_overlaps = [
        fragment for fragment in all_fragments
        if any(normalized(fragment) in question for question in prior_questions)
    ]
    return {
        "sources": sources,
        "observed_revision_count": len(observed),
        "observed_revisions_sha256": hashlib.sha256(
            json.dumps(sorted(observed)).encode()
        ).hexdigest(),
        "normalized_prior_questions": len(prior_questions),
        "overlapping_revisions": sorted(overlaps),
        "family_fragments_in_prior_questions": named_overlaps,
    }, prior_questions, normalized


def query_case(base_url, case):
    started = time.monotonic()
    record = {"id": case["id"]}
    try:
        reply = requests.post(
            base_url + "/v1/queries", json={"question": case["question"]}, timeout=75
        )
        record.update(http_status=reply.status_code, response=reply.json())
    except (ValueError, requests.RequestException) as exc:
        record["transport_error"] = type(exc).__name__
    record["wall_seconds"] = round(time.monotonic() - started, 3)
    print(json.dumps({"id": case["id"], "http_status": record.get("http_status"),
                      "wall_seconds": record["wall_seconds"]}), flush=True)
    return record


def covered(groups, ids):
    return sum(bool(set(group).intersection(ids)) for group in groups)


def stage_metrics(result, gold, baseline, evidence):
    stages = {}
    status = Counter()
    generation = Counter()
    citation_mismatches = []
    for row, expected, bare in zip(result, gold, baseline, strict=True):
        assert row["id"] == expected["id"] == bare["id"]
        answer = row.get("response") or {}
        status[answer.get("status", "unavailable")] += 1
        generation[answer.get("generation", "unavailable")] += 1
        trace = answer.get("trace") or []
        searches = [event.get("ids", []) for event in trace if event.get("action") == "search"]
        extensions = [
            event.get("ids", []) for event in trace
            if event.get("action") == "retrieve_product_details"
        ]
        cited_ids = []
        for citation in answer.get("evidence") or []:
            source = evidence.get(citation["id"])
            if source is None or any(
                citation.get(key) != source[column]
                for key, column in {
                    "id": "id", "title": "title", "revision": "revision",
                    "locator": "locator", "text": "body",
                }.items()
            ):
                citation_mismatches.append({"question_id": row["id"], "id": citation["id"]})
            cited_ids.append(citation["id"])
        initial = searches[0] if searches else []
        union = list(dict.fromkeys(id for hit_list in searches + extensions for id in hit_list))
        ids = {"bm25_5": bare["ids"][:5], "initial_5": initial[:5],
               "initial_all": initial, "search_union": union, "cited": cited_ids}
        groups = expected["support_groups"]
        stages[row["id"]] = {
            "search_trace_present": bool(searches),
            "expected_groups": len(groups),
            "stages": {
                name: {"hits": covered(groups, hits), "size": len(hits), "ids": hits}
                for name, hits in ids.items()
            },
        }
    return {
        "per_case": stages,
        "all_groups_covered": {
            name: sum(case["stages"][name]["hits"] == case["expected_groups"] for case in stages.values())
            for name in next(iter(stages.values()))["stages"]
        },
        "groups_covered": {
            name: sum(case["stages"][name]["hits"] for case in stages.values())
            for name in next(iter(stages.values()))["stages"]
        },
        "total_reference_groups": sum(case["expected_groups"] for case in stages.values()),
        "api_status": dict(status),
        "generation": dict(generation),
        "citation_mismatches": citation_mismatches,
        "wall_seconds": {
            "median": statistics.median(row["wall_seconds"] for row in result),
            "max": max(row["wall_seconds"] for row in result),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    root, dataset = args.root.resolve(), args.dataset.resolve()
    index = root / "outputs/rag/index.sqlite"
    manifest = dataset / "seal.json"
    questions_file, gold_file = dataset / "questions.json", dataset / "gold.json"
    questions, gold = load(questions_file), load(gold_file)
    assert len(questions) == len(gold) == 20
    for number, (case, expected) in enumerate(zip(questions, gold, strict=True), 1):
        assert set(case) == {"id", "question"} and case["id"] == expected["id"] == number
    with sqlite3.connect(index.as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        evidence = {row["id"]: dict(row) for row in db.execute(
            "SELECT id, revision, title, locator, body FROM evidence"
        )}
        products = {
            row["revision"]: row["title"] for row in evidence.values()
            if row["locator"] == "infobox"
        }
        version = db.execute("SELECT version FROM manifest").fetchone()[0]
        basic = {
            "index_version": version,
            "fingerprint": fingerprint(root, index),
            "questions_sha256": digest(questions_file),
            "gold_sha256": digest(gold_file),
            "runner_sha256": digest(Path(__file__)),
            "target_revisions": sorted({rev for case in gold for rev in case["target_revisions"]}),
        }
        if args.prepare:
            Exposure, known, normalized = development_exposure(root, evidence, products, gold)
            same = [case["id"] for case in questions if normalized(case["question"]) in known]
            if Exposure["overlapping_revisions"] or Exposure["family_fragments_in_prior_questions"] or same:
                parser.error(json.dumps({"revision_overlap": Exposure["overlapping_revisions"],
                                         "named_overlap": Exposure["family_fragments_in_prior_questions"],
                                         "duplicate_ids": same}, ensure_ascii=False))
            write_new(manifest, dict(basic, created_at=now(), development_exposure=Exposure,
                                     duplicate_question_ids=same,
                                     review_design="One author fixed labels before all calls."))
            return
        seal = load(manifest)
        if any(seal[key] != value for key, value in basic.items()):
            parser.error("Dataset, index, code or runner differs from the seal.")
        baseline = [
            {"id": case["id"], "ids": [row["id"] for row in find(db, case["question"], limit=5)]}
            for case in questions
        ]

    args.output.mkdir(parents=True, exist_ok=False)
    base_url = args.url.rstrip("/")
    health = requests.get(base_url + "/health", timeout=10)
    health.raise_for_status()
    if health.json().get("index_version") != version:
        parser.error("The service and sealed index versions differ.")
    started = now()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(lambda case: query_case(base_url, case), questions))
    write_new(args.output / "responses.json", result)
    after = fingerprint(root, index)
    matched_responses = [
        row["id"] for row in result if row.get("http_status") == 200
        and (row.get("response") or {}).get("index_version") == version
    ]
    metrics = stage_metrics(result, gold, baseline, evidence)
    write_new(args.output / "metrics.json", metrics)
    write_new(args.output / "run.json", {
        "started_at": started,
        "completed_at": now(),
        "endpoint": base_url + "/v1/queries",
        "parallelism": 2,
        "http_attempts_per_case": 1,
        "seal_sha256": digest(manifest),
        "responses_sha256": digest(args.output / "responses.json"),
        "fingerprint_unchanged": after == basic["fingerprint"],
        "dataset_unchanged": (
            digest(questions_file) == basic["questions_sha256"]
            and digest(gold_file) == basic["gold_sha256"]
        ),
        "matched_response_ids": matched_responses,
    })
    print(json.dumps({key: value for key, value in metrics.items() if key != "per_case"},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
