"""Seed-only prompt construction."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def make_prompt(job: dict) -> str:
    if "seed" in job:
        guide = (ROOT / "SEED_PROMPT.md").read_text(encoding="utf-8")
        if job.get("connection_name"):
            guide = (
                f"이번 실행에는 SFFWiki 연결 계정 이름 {json.dumps(job['connection_name'], ensure_ascii=False)}을 사용한다. 다른 연결로 바꾸지 않는다.\n"
                + guide
            )
        product = {
            key: job["seed"][key]
            for key in (
                "seed_id",
                "category",
                "manufacturer",
                "product_name",
                "model",
                "official_source_url",
                "wiki_match_title",
            )
            if key in job["seed"]
        }
        return (
            guide.replace("{{SEED_JSON}}", json.dumps(product, ensure_ascii=False))
            .replace("{{SEED_ID}}", job["seed"]["seed_id"])
            .replace("{{NONCE}}", job["nonce"])
        )
    raise ValueError("gallery_runner_archived")
