"""Export a product allowlist for Work or Codex without changing its source files."""

import argparse
import json
from pathlib import Path

from seed import CATEGORIES, load_seed


def export_products(seed=None, state=None, *, categories=None, limit=None, offset=0):
    selected_categories = set(categories or ())
    if selected_categories - set(CATEGORIES.values()):
        raise ValueError("지원하지 않는 category입니다.")
    if limit is not None and limit < 1:
        raise ValueError("--limit는 1 이상이어야 합니다.")
    if offset < 0:
        raise ValueError("--offset은 0 이상이어야 합니다.")
    if state is not None:
        if seed and state.get("seed_source", {}).get("sha256") != seed["sha256"]:
            raise ValueError("실행 기록과 seed 파일 해시가 다릅니다.")
        if any(job["state"] in {"claimed", "submitted"} for job in state["jobs"]):
            raise ValueError(
                "전송 중인 작업이 있습니다. 기존 실행기를 중지하고 저장 결과를 확인하세요."
            )
        products = [job["seed"] for job in state["jobs"] if job["state"] == "pending"]
    elif seed is not None:
        products = seed["products"]
    else:
        raise ValueError("--seed 또는 --state가 필요합니다.")
    if selected_categories:
        products = [p for p in products if p["category"] in selected_categories]
    products = products[offset : None if limit is None else offset + limit]
    return {
        **(
            {
                key: value
                for key, value in state.get("intent", {}).items()
                if key
                in {
                    "mode",
                    "account",
                    "wiki",
                    "run_key",
                    "draft_backend",
                    "policy_version",
                    "schema_version",
                }
            }
            if state
            else {}
        ),
        "products": [
            {
                key: p.get(key, "")
                for key in ("category", "manufacturer", "model", "official_source_url")
            }
            for p in products
        ],
        "count": len(products),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--state", type=Path, help="기존 장부에서 pending만 내보내기")
    parser.add_argument(
        "--category",
        action="append",
        choices=sorted(CATEGORIES.values()),
        help="분류 선택 (반복 가능)",
    )
    parser.add_argument("--limit", type=int, help="선택한 분류에서 내보낼 최대 제품 수")
    parser.add_argument(
        "--offset", type=int, default=0, help="분류 선택 후 건너뛸 제품 수"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        for source in (args.seed, args.state):
            if source and source.resolve() == args.output.resolve():
                raise ValueError("원본 파일을 덮어쓸 수 없습니다.")
        result = export_products(
            load_seed(args.seed) if args.seed else None,
            json.loads(args.state.read_text()) if args.state else None,
            categories=args.category,
            limit=args.limit,
            offset=args.offset,
        )
        # Never replace a prior allowlist accidentally.
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        print(f"{result['count']}개 제품을 {args.output}에 저장했습니다.")
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
