"""Replay labeled development questions on the local index. Exit nonzero on regression."""

import argparse
import json
from pathlib import Path

from sffwiki_rag.query import answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("cases", type=Path)
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if not cases:
        parser.error("평가 질문이 비어 있습니다.")
    passes = 0
    for case in cases:
        result = answer(args.index, **case["input"])
        want = case["expected"]
        evidence = {(row["revision"], row["locator"]) for row in result["evidence"]}
        actions = [step["action"] for step in result["trace"]]
        missing = [loc for loc in want["evidence"] if tuple(loc) not in evidence]
        passed = (
            result["status"] == want["status"]
            and not missing
            and all(text in result["answer"] for text in want["contains"])
            and actions.count("retrieve_configurations") == want["retries"]
        )
        passes += passed
        print(
            json.dumps(
                {
                    "qid": case["id"],
                    "passed": passed,
                    "status": result["status"],
                    "missing_evidence": missing,
                    "answer": result["answer"],
                    "actions": actions,
                    "index_version": result["index_version"],
                },
                ensure_ascii=False,
            )
        )
    print(f"개발 사례 {passes}/{len(cases)} 통과")
    return int(passes != len(cases))


if __name__ == "__main__":
    raise SystemExit(main())
