"""Audit source IDs and structured height checks against the frozen expectations."""

import argparse
import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path


def numeric(value):
    return Decimal(str(value))


def inline_ids(answer):
    return {
        int(piece)
        for group in re.findall(r"\[\s*(\d+(?:\s*,\s*\d+)*)\s*\]", answer)
        for piece in group.split(",")
    }


def check_structured(response, label):
    if response.get("generation") != "verified_constraints":
        return None
    traces = [
        event
        for event in response["trace"]
        if event["action"] == "evaluate_constraints"
    ]
    if not traces:
        return False
    checks = traces[-1]["checks"]
    if len(checks) != len(label["checks"]):
        return False
    for actual, expected in zip(
        sorted(checks, key=lambda row: row["evidence_id"]),
        sorted(label["checks"], key=lambda row: row["case_evidence"]),
        strict=True,
    ):
        if not (
            actual["evidence_id"] == expected["case_evidence"]
            and actual["axis"] == "CPU 쿨러 높이"
            and numeric(actual["limit"]) == numeric(expected["limit_mm"])
            and numeric(actual["actual"]) == numeric(expected["actual_mm"])
            and numeric(actual["margin"]) == numeric(expected["margin_mm"])
            and actual["satisfied"] is expected["fits_height"]
            and actual["actual_source"].get("evidence_id") == label["cooler_evidence"]
        ):
            return False
    return response["status"] == "answered"


def audit(labels, responses):
    results = []
    for label, record in zip(labels, responses, strict=True):
        assert label["id"] == record["id"]
        result = record.get("response", {})
        returned = {row["id"] for row in result.get("evidence", ())}
        cited = inline_ids(result.get("answer", ""))
        searches = [
            event["ids"]
            for event in result.get("trace", ())
            if event["action"] == "search"
        ]
        required = {ref for group in label["support_groups"] for ref in group}
        results.append(
            {
                "id": record["id"],
                "status": result.get("status"),
                "generation": result.get("generation"),
                "http_status": record.get("http_status"),
                "structured_check_pass": check_structured(result, label),
                "first_search_has_marked_sources": bool(searches)
                and required <= set(searches[0]),
                "returned_marked_sources": required <= returned,
                "inline_marked_sources": required <= cited,
                "cited_ids": sorted(cited),
                "provider_calls": result.get("metrics", {}).get("model_calls"),
            }
        )
    return {
        "status_counts": dict(Counter(r["status"] for r in results)),
        "generation_counts": dict(Counter(r["generation"] for r in results)),
        "structured_checks": {
            "passed": sum(r["structured_check_pass"] is True for r in results),
            "failed": sum(r["structured_check_pass"] is False for r in results),
            "not_structured": sum(r["structured_check_pass"] is None for r in results),
        },
        "first_search_has_marked_sources": sum(
            r["first_search_has_marked_sources"] for r in results
        ),
        "returned_marked_sources": sum(r["returned_marked_sources"] for r in results),
        "inline_marked_sources": sum(r["inline_marked_sources"] for r in results),
        "per_case": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gold", type=Path)
    parser.add_argument("responses", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = audit(
        json.loads(args.gold.read_text()), json.loads(args.responses.read_text())
    )
    output = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            file.write(output + "\n")
    else:
        print(output)


if __name__ == "__main__":
    main()
