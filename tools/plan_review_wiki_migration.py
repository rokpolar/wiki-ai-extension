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


FIXTURE_MARKER = "<!-- sffwiki:filter-test -->"
INITIAL_FIXTURES = ("테스트", "TestCPU", "Testcpu2", "TestDRAM")
# Curated titles and observed product-template aliases. A title match alone is
# insufficient: new changes also require the explicit fixture intent in the body.
FIXTURE_TEMPLATES = {
    "테스트": {"CPU"},
    "TestCPU": {"CPU"},
    "Testcpu2": {"CPU"},
    "TestDRAM": {"DRAM"},
    "테스트 메인보드": {"Motherboard", "메인보드"},
    "TestGPU": {"GPU"},
    "TestMotherboard": {"Motherboard", "메인보드"},
    "TestPSU": {"PSU"},
    "TestCPU쿨러": {"CPU쿨러"},
    "TestSSD": {"SSD"},
    "TestFan": {"Fan", "팬"},
    "TestMonitor": {"Monitor", "모니터"},
    "TestLaptop": {"Laptop", "노트북"},
    "TestMiniPC": {"MiniPC", "미니PC"},
    "TestTabletPC": {"TabletPC", "태블릿PC"},
    "Test잡템": {"잡템"},
}


def fixture_after(title, page):
    if page.get("ns", 0) != 0 or "missing" in page:
        raise ValueError("Expected an existing main-namespace fixture: " + title)
    before = page["revisions"][0]["slots"]["main"]["content"]
    if FIXTURE_MARKER in before:
        return before  # Preserve already marked source bytes exactly.
    code = mwparserfromhell.parse(before)
    top = code.filter_templates(recursive=False)
    accepted = {name.casefold() for name in FIXTURE_TEMPLATES[title]}

    def name(template):
        return re.sub(
            r"^(?:틀|template)\s*:\s*",
            "",
            str(template.name).replace("_", " ").strip(),
            flags=re.I,
        ).casefold()

    boxes = [template for template in top if name(template) in accepted]
    if len(boxes) != 1 or not top or top[0] is not boxes[0]:
        raise ValueError("Expected one top product fixture infobox: " + title)
    body = mwparserfromhell.parse(before.replace(str(boxes[0]), "", 1)).strip_code()
    explicit_example = "테스트용 예시 문서" in body
    board_proof = (
        title == "테스트 메인보드"
        and "틀의 동작을 확인하기 위해 만든 테스트 문서이다" in body
    )
    original_numbered_fixture = title == "Testcpu2" and all(
        f"테스트{index}" in body for index in (1, 2, 3)
    )
    if not (explicit_example or board_proof or original_numbered_fixture):
        raise ValueError("Fixture intent is not explicit in body: " + title)
    if (
        not boxes[0].has("문서 상태")
        or str(boxes[0].get("문서 상태").value).strip().casefold() != "test"
    ):
        boxes[0].add("문서 상태", "test\n")
    return FIXTURE_MARKER + "\n" + str(code)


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


def build(pages, *, fixtures_only=False):
    changes = []

    def add(title, after, kind, reason):
        page = pages[title]
        revision = page.get("revisions", [{}])[0]
        before = revision.get("slots", {}).get("main", {}).get("content", "")
        if before == after:
            return
        # MediaWiki stores new text without the file's final newline. An already
        # marked fixture returns above without normalizing any existing bytes.
        after = after.rstrip("\n")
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

    if not fixtures_only:
        for title, page in sorted(pages.items()):
            if not title.startswith("틀:") or "missing" in page:
                continue
            before = page["revisions"][0]["slots"]["main"]["content"]
            matches = list(
                re.finditer(
                    r"(<templatedata\b[^>]*>)(.*?)(</templatedata>)",
                    before,
                    re.S | re.I,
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
    fixture_titles = FIXTURE_TEMPLATES if fixtures_only else INITIAL_FIXTURES
    for title in fixture_titles:
        if fixtures_only and title not in pages:
            continue
        add(
            title,
            fixture_after(title, pages[title]),
            "fixture_state",
            "C02: 본문에서 예시·테스트임을 명시한 기존 자료에 상태 부여; 원문·제목·이력 보존",
        )

    if not fixtures_only:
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
    parser.add_argument(
        "--fixtures-only",
        action="store_true",
        help="Only curated product fixtures; leave templates and policy pages unchanged",
    )
    args = parser.parse_args()
    result = build(snapshot_pages(args.snapshots), fixtures_only=args.fixtures_only)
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
