"""Export a fixed Excel allowlist for native Work. Never call ChatGPT or modify its ledger."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

from seed import load_seed, validate_manifest

ROOT = Path(__file__).resolve().parent
PRODUCT_FIELDS = (
    "seed_id",
    "source_row",
    "category",
    "manufacturer",
    "product_name",
    "model",
    "official_source_url",
    "wiki_match_title",
    "queue_action",
)


def prepare(seed: dict, state: dict | None = None):
    selected = seed["products"]
    excluded = Counter()
    if state is not None:
        source = state.get("seed_source") or {}
        if (
            source.get("sha256") != seed["sha256"]
            or source.get("sheet") != seed["sheet"]
        ):
            raise ValueError("실행 기록과 Excel 원본이 다릅니다.")
        jobs = state.get("jobs")
        if not isinstance(jobs, list) or len(jobs) != len(selected):
            raise ValueError("장부의 seed 목록이 원본과 다릅니다.")
        expected = {p["seed_id"]: p for p in selected}
        pending, seen = set(), set()
        for job in jobs:
            product = job.get("seed", {})
            key = product.get("seed_id")
            if key not in expected or key in seen or product != expected[key]:
                raise ValueError("장부의 seed 행이 원본과 다릅니다.")
            seen.add(key)
            status = job.get("state")
            if status in {"claimed", "submitted"}:
                raise ValueError(
                    "전송 중인 Web 작업이 있습니다. 저장 상태를 먼저 확인하세요."
                )
            if status == "pending":
                pending.add(key)
            elif status in {"needs_review", "reported"}:
                excluded[status] += 1
            else:
                raise ValueError("알 수 없는 Web 작업 상태입니다.")
        selected = [p for p in selected if p["seed_id"] in pending]
    if not selected:
        raise ValueError("Work로 보낼 pending 항목이 없습니다.")
    if len(selected) > 1000:
        raise ValueError("Work manifest는 최대 1000개 제품만 지원합니다.")
    manifest = {
        "version": 1,
        "source": {
            "filename": Path(seed["path"]).name,
            "sha256": seed["sha256"],
            "sheet": seed["sheet"],
        },
        "products": [{k: p[k] for k in PRODUCT_FIELDS} for p in selected],
    }
    validate_manifest(manifest)
    return manifest, dict(excluded)


def write_bundle(output: Path, manifest: dict, excluded: dict, *, account_id: str):
    validate_manifest(manifest)
    if not re.fullmatch(r"[a-f0-9]{64}", account_id):
        raise ValueError("get_profile의 실제 account_id가 필요합니다.")
    # Never replace an older manifest/prompt whose scope may already be in Work.
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    batch_id = "seed_" + manifest["source"]["sha256"]
    prompt = (
        (ROOT / "WORK_PROMPT.md")
        .read_text(encoding="utf-8")
        .replace("{{BATCH_ID}}", batch_id)
        .replace("{{ACCOUNT_ID}}", account_id)
    )
    for filename, content in (
        ("seed-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2)),
        ("WORK_PROMPT.md", prompt),
        (
            "export-summary.json",
            json.dumps(
                {
                    "batch_id": batch_id,
                    "account_id": account_id,
                    "items": len(manifest["products"]),
                    "excluded": excluded,
                },
                ensure_ascii=False,
                indent=2,
            ),
        ),
    ):
        path = output / filename
        with path.open("x", encoding="utf-8") as handle:
            os.chmod(path, 0o600)
            handle.write(content + "\n")
    return batch_id


def main():
    parser = argparse.ArgumentParser(
        description="Excel pending 항목을 ChatGPT Work용으로 내보냅니다."
    )
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument(
        "--account-id", required=True, help="get_profile에서 확인한 실제 account_id"
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--state", type=Path, help="Web 장부에서 pending 행만 선택")
    selection.add_argument(
        "--all-seed",
        action="store_true",
        help="새 실행: Excel 전체 행을 명시적으로 선택",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="새 출력 폴더 (기존 폴더 덮어쓰기 금지)",
    )
    args = parser.parse_args()
    try:
        seed = load_seed(args.seed)
        state = (
            json.loads(args.state.read_text(encoding="utf-8")) if args.state else None
        )
        manifest, excluded = prepare(seed, state)
        batch = write_bundle(
            args.output, manifest, excluded, account_id=args.account_id
        )
    except (ValueError, OSError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(
        json.dumps(
            {
                "batch_id": batch,
                "items": len(manifest["products"]),
                "excluded": excluded,
                "output": str(args.output.resolve()),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
