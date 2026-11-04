#!/usr/bin/env python3
"""Create 후기 template, 부품링크 helper, Form:후기Form, and add part categories."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

DOCKER = ["sudo", "docker"]
DOCKER_CONTAINER = "sffwiki"
WIKI_USER = "Sffwikibot"
API_URL = "http://localhost/api.php"

# Canonical component infobox templates → category for PageForms autocomplete.
COMPONENT_CATEGORIES: dict[str, str] = {
    "틀:Case": "Case",
    "틀:CPU": "CPU",
    "틀:GPU": "GPU",
    "틀:Motherboard": "메인보드",
    "틀:PSU": "PSU",
    "틀:DRAM": "DRAM",
    "틀:CPU쿨러": "CPU쿨러",
    "틀:Fan": "Fan",
    "틀:Monitor": "Monitor",
    "틀:SSD": "SSD",
    "틀:잡템": "잡템",
}

# Review template part fields → PageForms autocomplete category.
REVIEW_PART_FIELDS: list[tuple[str, str, str | None]] = [
    ("CPU", "CPU", "CPU"),
    ("메인보드", "메인보드", "메인보드"),
    ("메모리", "메모리", "DRAM"),
    ("디스플레이", "디스플레이", "Monitor"),
    ("그래픽카드", "그래픽카드", "GPU"),
    ("저장장치", "저장장치", "SSD"),
    ("마우스", "마우스", "잡템"),
    ("키보드", "키보드", "잡템"),
    ("사운드기기", "사운드기기", "잡템"),
    ("파워서플라이", "파워서플라이", "PSU"),
    ("케이스", "케이스", "Case"),
    ("운영체제", "운영체제", None),
]

OTHER_REVIEW_FIELDS = ["사진", "작성자"]

CPU_RESTORE_REVID = 19


def api_get(params: dict[str, str]) -> dict:
    """Call MediaWiki API inside the sffwiki container."""
    query_parts = " ".join(
        f"--data-urlencode {json.dumps(f'{key}={value}')}"
        for key, value in {**params, "format": "json"}.items()
    )
    bash_cmd = f'curl -sG "{API_URL}" {query_parts}'
    cmd = [*DOCKER, "exec", DOCKER_CONTAINER, "bash", "-lc", bash_cmd]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def list_template_page_ids() -> dict[str, int]:
    """Map template titles to page IDs (avoids title encoding issues in curl)."""
    data = api_get(
        {
            "action": "query",
            "list": "allpages",
            "apnamespace": "10",
            "aplimit": "500",
        }
    )
    return {
        page["title"]: page["pageid"]
        for page in data["query"]["allpages"]
    }


def fetch_page_content(title: str, *, revid: int | None = None, page_id: int | None = None) -> str:
    """Fetch wikitext for a page or old revision."""
    params: dict[str, str] = {
        "action": "query",
        "prop": "revisions",
        "rvprop": "content",
    }
    if revid is not None:
        params["revids"] = str(revid)
    elif page_id is not None:
        params["pageids"] = str(page_id)
    else:
        params["titles"] = title
    data = api_get(params)
    pages = data["query"]["pages"]
    page = next(iter(pages.values()))
    if "missing" in page:
        return ""
    return page["revisions"][0]["*"]


def add_category_to_template(content: str, category: str) -> str:
    """Append [[분류:…]] inside <includeonly> if not already present."""
    marker = f"[[분류:{category}]]"
    if marker in content:
        return content
    if "|}</includeonly>" not in content:
        raise ValueError("Expected '|}</includeonly>' marker in template")
    return content.replace(
        "|}</includeonly>",
        f"|}}\n{marker}\n</includeonly>",
        1,
    )


def build_partlink_template() -> str:
    """Helper template: render wikilink from exact page title."""
    return """<includeonly>{{#if:{{{1|}}}
|{{#if:{{{2|}}}
|[[{{{1}}}|{{{2}}}]]
|[[{{{1}}}]]
}}
|—
}}</includeonly><noinclude>
== 사용법 ==
부품 문서를 정확한 '''문서 제목'''으로 링크합니다. 자유 텍스트가 아닌 기존 문서 제목을 넣어야 합니다.

<pre>
{{부품링크|Intel_Core_i9-14900K}}
{{부품링크|ASUS_ROG_STRIX_B850-I|ASUS ROG STRIX B850-I}}
</pre>

<templatedata>
{
\t"description": "부품 위키 문서를 정확한 문서 제목으로 링크합니다.",
\t"params": {
\t\t"1": {
\t\t\t"label": "문서",
\t\t\t"description": "정확한 위키 문서 제목",
\t\t\t"type": "wiki-page-name",
\t\t\t"required": true
\t\t},
\t\t"2": {
\t\t\t"label": "표시",
\t\t\t"description": "링크에 보일 텍스트 (선택)",
\t\t\t"type": "string"
\t\t}
\t}
}
</templatedata></noinclude>"""


def spec_row(label: str, field: str, *, free_text: bool = False, last: bool = False) -> str:
    """One row in the system spec table."""
    if free_text:
        cell = "{{#if:{{{" + field + "|}}}|{{{" + field + "}}}|—}}"
    else:
        cell = "{{부품링크|{{{" + field + "|}}}}}"
    header_border = "" if last else " border-bottom: 1px solid white;"
    cell_border = "" if last else " border-bottom: 1px solid #ccc;"
    return (
        f"! style=\"background-color: #032F40; color: white; padding: 0.5em; "
        f"width: 28%;{header_border}\" | {label}\n"
        f"| style=\"padding: 0.5em;{cell_border} "
        f"background-color: white; color: black;\" | {cell}"
    )


def build_review_template() -> str:
    """Main 후기 infobox + system spec table."""
    rows = []
    for index, (label, field, category) in enumerate(REVIEW_PART_FIELDS):
        rows.append(
            spec_row(
                label,
                field,
                free_text=(category is None),
                last=(index == len(REVIEW_PART_FIELDS) - 1),
            )
        )
    table_body = "\n|-\n".join(rows)
    all_fields = [f for _, f, _ in REVIEW_PART_FIELDS] + OTHER_REVIEW_FIELDS
    usage_lines = "\n".join(f"|{f} = " for f in all_fields)
    params_json = ",\n\t\t".join(
        f'"{f}": {{"description": "정확한 위키 문서 제목", "type": "wiki-page-name"}}'
        if f not in ("운영체제", "사진", "작성자")
        else f'"{f}": {{}}'
        for f in all_fields
    )

    return (
        "<includeonly>"
        "{{#if:{{{사진|}}}|\n"
        '{{!}} colspan="2" style="text-align: center; padding: 0.5em; margin-bottom: 0.5em;" '
        "{{!}} [[파일:{{{사진}}}|400px]]\n"
        "}}\n"
        "'''시스템 사양'''\n"
        '{| class="wikitable" style="width: 100%; border: 2px solid #032F40; '
        'border-collapse: collapse; font-size: 95%;"\n'
        "|-\n"
        f"{table_body}\n"
        "|}\n"
        "{{#if:{{{작성자|}}}|\n"
        "''작성자:'' {{{작성자}}}\n"
        "}}\n"
        "[[분류:후기]]\n"
        "</includeonly><noinclude>\n"
        "== 사용법 ==\n"
        "빌드/시스템 후기 문서 상단에 배치합니다. 부품 필드에는 '''정확한 위키 문서 제목'''을 넣습니다.\n"
        "PageForms [[Form:후기Form]]으로 작성하면 자동완성에서 문서를 선택할 수 있습니다.\n"
        "\n"
        "<pre>\n"
        f"{{{{후기\n{usage_lines}\n}}}}\n"
        "</pre>\n"
        "\n"
        "<templatedata>\n"
        "{\n"
        '\t"description": "PC 빌드/시스템 후기 — 부품은 정확한 위키 문서 제목으로 참조",\n'
        '\t"params": {\n'
        f"\t\t{params_json}\n"
        "\t}\n"
        "}\n"
        "</templatedata></noinclude>"
    )


def form_field(field: str, category: str | None) -> str:
    """PageForms field with optional category combobox."""
    if category:
        return (
            f"{{{{{{field|{field}|input type=combobox|"
            f"values from category={category}}}}}}}"
        )
    return f"{{{{{{field|{field}}}}}}}"


def build_review_form() -> str:
    """PageForms form for 후기 pages."""
    form_rows = []
    for label, field, category in REVIEW_PART_FIELDS:
        form_rows.append(f"! {label}:\n| {form_field(field, category)}")
    form_rows.append("! 사진:\n| {{{field|사진|uploadable|image preview}}}")
    form_rows.append("! 작성자:\n| {{{field|작성자}}}")
    form_table = "\n|-\n".join(form_rows)

    return f"""<noinclude>
이것은 '''후기Form''' 폼입니다.
새 후기 문서를 만들려면 아래에 문서 이름을 입력하세요.

부품 필드는 '''자동완성 목록에서 선택'''하세요. 직접 입력하면 문서 제목이 어긋나 링크가 깨질 수 있습니다.

{{{{#forminput:form=후기Form}}}}

[[분류:Forms]]
</noinclude><includeonly>
<div id="wikiPreview" style="display: none; padding-bottom: 25px; margin-bottom: 25px; border-bottom: 1px solid #AAAAAA;"></div>

== 후기 틀 ==
{{{{for template|후기}}}}
{{{{| class="formtable"
{form_table}
}}}}
{{{{end template}}}}

== 후기 ==
''빌드 사진·조립 후기·사용감 등 본문을 적는 영역입니다.''
{{{{section|후기|level=2|rows=20}}}}

'''편집 요약:''' {{{{standard input|summary}}}}

{{{{standard input|minor edit}}}} {{{{standard input|watch}}}}

{{{{standard input|save}}}} {{{{standard input|preview}}}} {{{{standard input|changes}}}} {{{{standard input|cancel}}}}
</includeonly>"""


def build_test_review_page() -> str:
    """Test page: valid link + intentional typo for verification."""
    return """{{후기
|CPU = Testcpu2
|메인보드 = 테스트 메인보드
|메모리 =
|디스플레이 =
|그래픽카드 =
|저장장치 =
|마우스 =
|키보드 =
|사운드기기 =
|파워서플라이 =
|운영체제 = Windows 11
|케이스 =
|작성자 = 테스트
}}

== 후기 ==
이 문서는 후기 틀 링크 동작을 확인하기 위한 테스트입니다.

* CPU·메인보드: 기존 부품 문서로 연결되어야 합니다.
* 의도적 오타 테스트: [[Asus b850i rog]] (빨간 링크)

[[분류:후기]]
[[분류:테스트]]
"""


def save_page(title: str, text: str, summary: str, *, dry_run: bool = False) -> None:
    """Save a wiki page via docker edit.php."""
    if dry_run:
        print(f"[dry-run] Would save: {title} ({len(text)} bytes)")
        return
    cmd = [
        *DOCKER,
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


def update_component_categories(*, dry_run: bool = False) -> None:
    """Add [[분류:…]] to each component infobox template."""
    page_ids = list_template_page_ids()
    for title, category in COMPONENT_CATEGORIES.items():
        if title == "틀:CPU":
            content = fetch_page_content(title, revid=CPU_RESTORE_REVID)
            if not content:
                raise RuntimeError("Could not restore 틀:CPU from revision 19")
            summary = f"CPU 틀 복구 + [[분류:{category}]] 자동 추가"
        else:
            page_id = page_ids.get(title)
            if page_id is None:
                print(f"Skip (missing): {title}")
                continue
            content = fetch_page_content(title, page_id=page_id)
            if not content:
                print(f"Skip (empty): {title}")
                continue
            summary = f"[[분류:{category}]] 자동 추가 (후기 틀 부품 참조용)"
        updated = add_category_to_template(content, category)
        if updated == content and title != "틀:CPU":
            print(f"Unchanged: {title}")
            continue
        save_page(title, updated, summary, dry_run=dry_run)


def create_review_pages(*, dry_run: bool = False, with_test: bool = True) -> None:
    """Create 부품링크, 후기 template, and Form:후기Form."""
    save_page(
        "틀:부품링크",
        build_partlink_template(),
        "부품링크 헬퍼 틀 생성 (정확한 문서 제목 wikilink)",
        dry_run=dry_run,
    )
    save_page(
        "틀:후기",
        build_review_template(),
        "후기 틀 생성 (시스템 사양 + 부품링크 참조)",
        dry_run=dry_run,
    )
    save_page(
        "Form:후기Form",
        build_review_form(),
        "후기Form PageForms 폼 생성 (부품 combobox 자동완성)",
        dry_run=dry_run,
    )
    if with_test:
        save_page(
            "후기_틀_테스트",
            build_test_review_page(),
            "후기 틀 링크 동작 테스트 문서",
            dry_run=dry_run,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Create 후기 template and part categories.")
    parser.add_argument("--dry-run", action="store_true", help="Print actions only.")
    parser.add_argument(
        "--skip-categories",
        action="store_true",
        help="Skip updating component template categories.",
    )
    parser.add_argument(
        "--skip-test",
        action="store_true",
        help="Skip creating test review page.",
    )
    args = parser.parse_args()

    if not args.skip_categories:
        update_component_categories(dry_run=args.dry_run)
    create_review_pages(dry_run=args.dry_run, with_test=not args.skip_test)
    return 0


if __name__ == "__main__":
    sys.exit(main())
