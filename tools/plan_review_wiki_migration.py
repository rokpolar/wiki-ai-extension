#!/usr/bin/env python3
"""Build a reviewable, revision-bound operational wiki change manifest offline.

This does not research or publish product documents. Inputs are saved public API
snapshots; the companion MediaWiki maintenance tool applies only these scoped edits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import mwparserfromhell

ROOT = Path(__file__).resolve().parents[1]


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def snapshot_pages(paths):
    pages = {}
    for path in paths:
        payload = json.loads(path.read_text())
        for page in payload["pages"]["query"]["pages"]:
            previous = pages.get(page["title"])
            if previous is not None and previous != page:
                raise ValueError("Snapshots disagree: " + page["title"])
            pages[page["title"]] = page
    return pages


def build(pages):
    changes = []

    def add(title, after, kind, reason):
        # MediaWiki stores these text pages without the file's final newline.
        # Preserve leading whitespace and all internal wikitext exactly.
        after = after.rstrip("\n")
        page = pages[title]
        revision = page.get("revisions", [{}])[0]
        before = revision.get("slots", {}).get("main", {}).get("content", "")
        if before == after:
            return
        changes.append(
            {
                "title": title,
                "page_id": page.get("pageid", 0),
                "base_revision_id": revision.get("revid", 0),
                "before": before,
                "after": after,
                "before_sha256": digest(before),
                "after_sha256": digest(after),
                "operation_kind": kind,
                "reason": reason,
            }
        )

    for title, page in sorted(pages.items()):
        if not title.startswith("틀:") or "missing" in page:
            continue
        before = page["revisions"][0]["slots"]["main"]["content"]
        matches = list(
            re.finditer(
                r"(<templatedata\b[^>]*>)(.*?)(</templatedata>)", before, re.S | re.I
            )
        )
        if len(matches) != 1:
            raise ValueError("Expected one TemplateData block: " + title)
        match = matches[0]
        data = json.loads(match[2])
        data.setdefault("params", {}).setdefault(
            "정규화 사양",
            {
                "type": "string",
                "description": "단위·축·구성 조건을 보존하는 nowiki JSON v1. 표시 사양 변경 시 재생성합니다.",
            },
        )
        data["params"].setdefault(
            "문서 상태",
            {
                "type": "string",
                "description": "production 또는 test. 시험 자료는 공개 제품 검색·필터에서 제외합니다.",
            },
        )
        after = (
            before[: match.start(2)]
            + "\n"
            + json.dumps(data, ensure_ascii=False, indent=2)
            + "\n"
            + before[match.end(2) :]
        )
        add(
            title,
            after,
            "templatedata",
            "C01/C02: 기존 TemplateData를 유지하며 메타데이터 두 인수만 추가",
        )

    add(
        "틀:HDD",
        (ROOT / "sffwiki/pages/Template_HDD.wikitext").read_text(),
        "templatedata",
        "독립 HDD 인포박스와 사양 계약 추가",
    )
    for title in ("테스트", "TestCPU", "Testcpu2", "TestDRAM"):
        before = pages[title]["revisions"][0]["slots"]["main"]["content"]
        if "테스트" not in before:
            raise ValueError("Fixture intent is not explicit in body: " + title)
        code = mwparserfromhell.parse(before)
        boxes = [
            t
            for t in code.filter_templates(recursive=False)
            if str(t.name).strip() in {"CPU", "DRAM"}
        ]
        if len(boxes) != 1:
            raise ValueError("Expected one fixture infobox: " + title)
        boxes[0].add("문서 상태", "test\n")
        after = str(code)
        if "<!-- sffwiki:filter-test -->" not in after:
            after = "<!-- sffwiki:filter-test -->\n" + after
        add(
            title,
            after,
            "fixture_state",
            "C02: 본문에서 예시·테스트임을 명시한 기존 자료에 상태 부여; 원문·제목·이력 보존",
        )

    for title, filename in {
        "대문": "Main_Page.wikitext",
        "Sffwiki:소개": "About.wikitext",
        "Sffwiki:개인정보처리방침": "Privacy_Policy.wikitext",
        "Sffwiki:면책 조항": "Disclaimers.wikitext",
    }.items():
        add(
            title,
            (ROOT / "sffwiki/pages" / filename).read_text(),
            "policy",
            "B11: 탐색·작업실·공개 정책 안내; 사용자 확인 운영자와 문의 경로",
        )
    return {"version": 1, "review": "2026-10-23", "changes": changes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build(snapshot_pages(args.snapshots))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "changes": len(result["changes"]),
                "titles": [c["title"] for c in result["changes"]],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
