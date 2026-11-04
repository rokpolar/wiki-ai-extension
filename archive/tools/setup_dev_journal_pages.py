#!/usr/bin/env python3
"""Create or update Sffwiki dev journal hub and version subpages."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from textwrap import dedent

DOCKER_CONTAINER = "sffwiki"
WIKI_USER = "Sffwikibot"

HUB_TITLE = "Sffwiki:개발 일지"
CATEGORY_TITLE = "분류:개발일지"
SUBPAGE_PREFIX = "Sffwiki:개발 일지/"
VERSION_PATTERN = re.compile(r"^v\d+\.\d+\.\d+$")


def normalize_version(version: str) -> str:
    version = version.strip()
    if not version.startswith("v"):
        version = f"v{version}"
    if not VERSION_PATTERN.match(version):
        raise ValueError(f"버전 형식이 올바르지 않습니다: {version} (예: v0.1.0)")
    return version


def build_category_wikitext() -> str:
    return dedent(
        """\
        sffwiki 개발 및 업데이트 관련 문서 분류입니다.

        [[Sffwiki:개발 일지|개발 일지 허브로 이동]]
        """
    ).strip()


def build_hub_wikitext(*, current_version: str, releases: list[tuple[str, str]]) -> str:
    release_lines = "\n".join(
        f"* [[{SUBPAGE_PREFIX}{version}|{version}]] — {summary}"
        for version, summary in releases
    )
    return dedent(
        f"""\
        이 문서는 sffwiki의 개발 및 업데이트 내역을 버전별로 기록하는 허브 페이지입니다.

        == 현재 버전 ==
        '''{current_version}'''

        == 기록 방법 ==
        * 릴리스·배포 단위마다 버전별 서브페이지를 만듭니다.
        * 서브페이지 제목 형식: <code>{SUBPAGE_PREFIX}v0.1.0</code> (semver)
        * 각 항목에 <code>[[분류:개발일지]]</code> 분류를 붙입니다.
        * 편집 요약 예: <code>개발일지: v0.2.0 릴리스 노트</code>

        == 영역 ==
        * [[Sffwiki:AI Extension 변경 이력]] (예정)
        * [[Sffwiki:위키 설정 변경 이력]] (예정)
        * [[Sffwiki:템플릿 변경 이력]] (예정)

        == 버전별 변경 ==
        {release_lines}

        [[분류:개발일지]]
        """
    ).strip()


def build_subpage_wikitext(
    version: str,
    *,
    overview: str,
    changes: list[str],
    impact: str,
    related: list[str] | None = None,
) -> str:
    lines = [
        "== 개요 ==",
        overview.strip(),
        "",
        "== 변경 사항 ==",
        *[f"* {item}" for item in changes],
        "",
        "== 영향 ==",
        impact.strip(),
    ]
    if related:
        lines.extend(["", "== 관련 ==", *[f"* {item}" for item in related]])
    lines.extend(["", "[[분류:개발일지]]"])
    return "\n".join(lines)


def save_page(title: str, text: str, summary: str, *, dry_run: bool = False) -> None:
    if dry_run:
        print(f"[dry-run] {title}")
        print(text)
        print()
        return

    cmd = [
        "docker",
        "exec",
        "-i",
        DOCKER_CONTAINER,
        "php",
        "maintenance/run.php",
        "edit.php",
        "-u",
        WIKI_USER,
        "-s",
        summary,
        title,
    ]
    result = subprocess.run(cmd, input=text, text=True, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to save {title}\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )
    print(f"Saved: {title}")


def save_redirect(from_title: str, to_title: str, *, dry_run: bool = False) -> None:
    text = f"#넘겨주기 [[{to_title}]]"
    save_page(from_title, text, f"개발일지: {from_title} → {to_title} 넘겨주기", dry_run=dry_run)


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up Sffwiki dev journal pages.")
    parser.add_argument(
        "--version",
        default="v0.1.0",
        help="Version for the subpage (semver, e.g. v0.1.0). Default: v0.1.0.",
    )
    parser.add_argument(
        "--summary",
        default="개발 일지 허브·버전 기반 구조 세팅",
        help="One-line summary shown on the hub page.",
    )
    parser.add_argument(
        "--migrate-date-page",
        default="2026-06-19",
        help="Old date-based subpage to redirect (empty to skip).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print wikitext only.")
    args = parser.parse_args()

    version = normalize_version(args.version)
    releases = [(version, args.summary)]

    pages = [
        (CATEGORY_TITLE, build_category_wikitext(), "개발일지 분류 갱신"),
        (
            HUB_TITLE,
            build_hub_wikitext(current_version=version, releases=releases),
            "개발 일지 허브: 버전 기반 구조로 갱신",
        ),
        (
            f"{SUBPAGE_PREFIX}{version}",
            build_subpage_wikitext(
                version,
                overview=args.summary,
                changes=[
                    f"[[{HUB_TITLE}]] 허브 페이지 생성",
                    f"[[{CATEGORY_TITLE}]] 분류 생성",
                    f"버전별 서브페이지 구조 도입 (<code>{SUBPAGE_PREFIX}v0.1.0</code>)",
                ],
                impact="기존 문서에 영향 없음. 운영·개발 기록용 메타 문서 추가.",
                related=[f"[[{HUB_TITLE}]]"],
            ),
            f"개발일지: {version} 릴리스 노트",
        ),
    ]

    for title, text, summary in pages:
        save_page(title, text, summary, dry_run=args.dry_run)

    if args.migrate_date_page:
        old_title = f"{SUBPAGE_PREFIX}{args.migrate_date_page}"
        new_title = f"{SUBPAGE_PREFIX}{version}"
        save_redirect(old_title, new_title, dry_run=args.dry_run)

    return 0


if __name__ == "__main__":
    sys.exit(main())
