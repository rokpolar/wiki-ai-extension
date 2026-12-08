"""Send a finite set of requests through the RAG HTTP API and report latency and outcomes."""

import argparse
import asyncio
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx
from load_probe import latency_summary


DIAGNOSTIC_FIELDS = {
    "model_call": ("stage", "served_model", "http_status", "finish_reason", "error"),
    "search": ("ids",),
    "retrieve_product_details": ("scope", "added_ids"),
    "recovery_skipped": ("reason",),
    "generation_rejected": ("reason", "attempt"),
    "validate_citations": ("valid", "cited_ids", "selected_ids"),
    "verify_answer": ("supported", "complete", "gap", "evidence_ids", "attempt"),
}


async def probe(url, cases, requests, workers, spacing, metrics_headers=None):
    semaphore = asyncio.Semaphore(workers)
    async with httpx.AsyncClient(base_url=url, timeout=75, trust_env=False) as client:
        health = (await client.get("/health")).raise_for_status().json()
        before = None
        if metrics_headers:
            before = (
                (await client.get("/internal/metrics", headers=metrics_headers))
                .raise_for_status()
                .json()
            )
        started = time.monotonic()

        async def attempt(number):
            case = cases[number % len(cases)]
            due = started + number * spacing
            await asyncio.sleep(max(0, due - time.monotonic()))
            async with semaphore:
                begin = time.monotonic()
                result = {
                    "attempt": number + 1,
                    "case": case["id"],
                    "client_wait_ms": round(max(0, begin - due) * 1000, 2),
                }
                try:
                    response = await client.post(
                        "/v1/queries", json={"question": case["question"]}
                    )
                    result["http_status"] = response.status_code
                    answer = response.json()
                    if response.status_code == 200:
                        content = answer["answer"]
                        expected = case["expect"]
                        result.update(
                            status=answer["status"],
                            matched=(
                                answer["status"] == expected["status"]
                                and all(
                                    re.search(pattern, content, re.IGNORECASE)
                                    for pattern in expected["patterns"]
                                )
                            ),
                            answer=content,
                            diagnostics=[
                                {
                                    "action": event["action"],
                                    **{
                                        field: event[field]
                                        for field in DIAGNOSTIC_FIELDS[event["action"]]
                                        if field in event
                                    },
                                }
                                for event in answer.get("trace", ())
                                if event.get("action") in DIAGNOSTIC_FIELDS
                            ],
                            index_version=answer.get("index_version"),
                            provider_calls=answer["metrics"]["model_calls"],
                            usage_complete=answer["metrics"]["usage_complete"],
                            total_chat_tokens=answer["metrics"]["tokens"][
                                "total_tokens"
                            ],
                        )
                    else:
                        result["code"] = answer.get("code", "unknown")
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    result["observed_error"] = type(exc).__name__
                now = time.monotonic()
                result["elapsed_ms"] = round((now - begin) * 1000, 2)
                result["scheduled_to_response_ms"] = round((now - due) * 1000, 2)
                return result

        results = await asyncio.gather(*(attempt(i) for i in range(requests)))
        elapsed = time.monotonic() - started
        after = None
        if metrics_headers:
            after = (
                (await client.get("/internal/metrics", headers=metrics_headers))
                .raise_for_status()
                .json()
            )

    latencies = defaultdict(list)
    for result in results:
        category = str(result.get("http_status", "transport"))
        latencies[category].append(result["elapsed_ms"] / 1000)
    successful = [
        result
        for result in results
        if result.get("http_status") == 200 and "matched" in result
    ]
    return {
        "health": health,
        "config": {
            "requests": requests,
            "workers": workers,
            "spacing_seconds": spacing,
        },
        "elapsed_seconds": round(elapsed, 3),
        "http_counts": {key: len(values) for key, values in sorted(latencies.items())},
        "latency_ms": {
            key: latency_summary(values) for key, values in sorted(latencies.items())
        },
        "scheduled_latency_ms": latency_summary(
            [r["scheduled_to_response_ms"] / 1000 for r in results]
        ),
        "answer_counts": dict(Counter(r["status"] for r in successful)),
        "expected_answers": sum(r["matched"] for r in successful),
        "successful_answer_count": len(successful),
        "error_codes": dict(Counter(r["code"] for r in results if "code" in r)),
        "observed_errors": dict(
            Counter(r["observed_error"] for r in results if "observed_error" in r)
        ),
        "successful_request_model_calls": sum(r["provider_calls"] for r in successful),
        "successful_request_chat_tokens": sum(
            r["total_chat_tokens"] or 0 for r in successful
        ),
        "metrics_before": before,
        "metrics_after": after,
        "attempts": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8768")
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--case", help="Use only this fixture ID")
    parser.add_argument("--requests", type=int, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--spacing", type=float, default=1)
    parser.add_argument("--metrics-token-file", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (
        not 1 <= args.requests <= 64
        or not 1 <= args.workers <= 32
        or not 0 <= args.spacing <= 30
    ):
        parser.error("use 1–64 requests, 1–32 workers, and a spacing of 0–30 seconds")
    cases = json.loads(args.cases.read_text())
    if args.case:
        cases = [case for case in cases if case["id"] == args.case]
    if not cases:
        parser.error("no matching cases")
    for case in cases:
        for pattern in case["expect"]["patterns"]:
            re.compile(pattern)
    headers = None
    if args.metrics_token_file:
        token = args.metrics_token_file.read_text().strip()
        headers = {"Authorization": f"Bearer {token}"}
    # Reserve the name before making any paid requests.
    with args.output.open("x", encoding="utf-8") as file:
        result = asyncio.run(
            probe(args.url, cases, args.requests, args.workers, args.spacing, headers)
        )
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(
        json.dumps(
            {
                k: v
                for k, v in result.items()
                if k
                not in {
                    "attempts",
                    "metrics_before",
                    "metrics_after",
                }
            },
            ensure_ascii=False,
        )
    )
    if (
        result["observed_errors"]
        or result["expected_answers"] != result["successful_answer_count"]
        or not result["successful_answer_count"]
        or set(result["http_counts"]) - {"200", "429"}
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
