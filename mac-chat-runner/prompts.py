"""Seed-only prompt construction."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROMPT_VERSION = "2026-10-24.1"


def make_prompt(job: dict) -> str:
    if "seed" in job:
        guide = job.get("prompt_template") or (ROOT / "SEED_PROMPT.md").read_text(
            encoding="utf-8"
        )
        intent = job["intent"]
        guide = (
            f"고정 실행: mode={intent['mode']}; account={intent['account']}; wiki={intent['wiki']}; run_key={intent['run_key']}; policy={intent['policy_version']}; schema={intent['schema_version']}. 다른 계정·위키·모드를 사용하지 않는다.\n"
            + guide
        )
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
            .replace("{{MODE}}", intent["mode"])
            .replace("{{RUN_KEY}}", intent["run_key"])
        )
    raise ValueError("gallery_runner_archived")
