#!/usr/bin/env python3
"""Create 틀:TabletPC, 틀:태블릿PC redirect, and Form:TabletPCForm on local sffwiki."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from mediawiki_client import _connect_site

FIELDS = [
    "이름",
    "제조사",
    "프로세서",
    "메모리 용량",
    "저장장치",
    "그래픽",
    "운영체제",
    "디스플레이",
    "해상도",
    "화면 비율",
    "밝기",
    "주사율",
    "터치·펜",
    "연결",
    "배터리 용량",
    "충전 전력",
    "크기",
    "무게",
    "출시일",
    "출시가격",
]

FIELD_LABELS = {
    "이름": "이름",
    "사진": "사진",
    "제조사": "제조사",
    "프로세서": "프로세서",
    "메모리 용량": "메모리 용량",
    "저장장치": "저장장치",
    "그래픽": "그래픽",
    "운영체제": "운영체제",
    "디스플레이": "디스플레이",
    "해상도": "해상도",
    "화면 비율": "화면 비율",
    "밝기": "밝기",
    "주사율": "주사율",
    "터치·펜": "터치·펜",
    "연결": "연결",
    "배터리 용량": "배터리 용량",
    "충전 전력": "충전 전력",
    "크기": "크기",
    "무게": "무게",
    "출시일": "출시일",
    "출시가격": "출시가격",
}


def mw_param(name: str, default: str = "") -> str:
    """미디어위키 템플릿 파라미터 placeholder 문자열을 만든다."""
    if default:
        return "{{{" + name + "|" + default + "}}}"
    return "{{{" + name + "|}}}"


def row(label: str, param_name: str, *, last: bool = False) -> str:
    """인포박스 테이블 한 행의 위키텍스트를 생성한다."""
    border = "" if last else " border-bottom: 1px solid white;"
    cell_border = "" if last else " border-bottom: 1px solid #ccc;"
    return (
        f"! style=\"background-color: #046a8f; color: white; padding: 0.5em; "
        f"width: 35%;{border}\" | {label}\n"
        f"| style=\"padding: 0.5em;{cell_border} background-color: white; "
        f"color: black;\" | {param_name}"
    )


def build_template_wikitext() -> str:
    """틀:TabletPC 인포박스 위키텍스트 전체를 생성한다."""
    all_fields = ["이름", "사진", *FIELDS[1:]]
    rows = [
        row(FIELD_LABELS["이름"], mw_param("이름", "{{PAGENAME}}")),
        "{{#if:{{{사진|}}}|\n"
        "{{!}} colspan=\"2\" style=\"text-align: center; padding: 0.5em; "
        "border-bottom: 1px solid #ccc; background-color: white;\" "
        "{{!}} [[파일:{{{사진}}}|250px]]\n"
        "}}",
    ]
    for field in FIELDS[1:-1]:
        rows.append("|-")
        rows.append(row(FIELD_LABELS[field], mw_param(field)))
    rows.append("|-")
    rows.append(row(FIELD_LABELS["출시가격"], mw_param("출시가격"), last=True))

    table_body = "\n|-\n".join(rows)
    usage_lines = "\n".join(f"|{f} = " for f in all_fields)
    params_json = ",\n\t\t".join(f'"{f}": {{}}' for f in all_fields)

    return f"""<includeonly>{{{{| style="float: right; clear: right; width: 300px; border: 2px solid #046a8f; border-collapse: collapse; margin: 0 0 1em 1em; font-size: 90%; text-align: left;"
|-
! colspan="2" style="background-color: #046a8f; color: white; padding: 0.5em; text-align: center; font-size: 1.2em;" | 태블릿PC
|-
{table_body}
|}}</includeonly><noinclude>
== 사용법 ==
일반 문서에 적용할 때는 아래 양식을 복사하여 내용을 채워 사용하세요. 사진은 `파일명.jpg` 형식으로 확장자까지 입력하면 됩니다.

<pre>
{{{{태블릿PC
{usage_lines}
}}}}
</pre>
<templatedata>
{{
\t"params": {{
\t\t{params_json}
\t}}
}}
</templatedata></noinclude>"""


def _form_field(field: str) -> str:
    """한 줄 폼 필드. 사진은 파일 업로드(uploadable)로 받는다.

    PageForms 필드는 삼중 중괄호({{{field|...}}})이며, f-string의 중괄호
    이스케이프로 인한 버그를 피하기 위해 일반 문자열로 조립한다.
    """
    label = FIELD_LABELS.get(field, field)
    if field == "사진":
        tag = "{{{field|사진|uploadable|image preview}}}"
    else:
        tag = "{{{field|" + field + "}}}"
    return "! " + label + ":\n| " + tag


def build_form_wikitext() -> str:
    """Form:TabletPCForm PageForms 폼 위키텍스트를 생성한다."""
    form_table = "\n|-\n".join(
        _form_field(field) for field in ["이름", "사진", *FIELDS[1:]]
    )

    # 일반(비 f-string) 템플릿 + 플레이스홀더 — PageForms 삼중 중괄호를 그대로 작성.
    body = """<noinclude>
이것은 '''TabletPCForm''' 폼입니다.
새 문서를 만들려면 아래에 문서 이름을 입력하세요. 이미 같은 이름의 문서가 있으면 편집 폼으로 이동합니다.

{{#forminput:form=TabletPCForm}}

[[분류:Forms]]
</noinclude><includeonly>
<div id="wikiPreview" style="display: none; padding-bottom: 25px; margin-bottom: 25px; border-bottom: 1px solid #AAAAAA;"></div>

== 인포박스 (태블릿PC) ==
{{{for template|태블릿PC}}}
{| class="formtable"
__FORM_TABLE__
|}
{{{end template}}}

== 1. 개요 ==
''제품의 핵심 특징과 포지셔닝을 1~2단락으로 요약하는 영역입니다.''
{{{section|1. 개요|level=2|rows=8}}}

== 2. 본문 ==
''상세 스펙·디자인·성능·사용기 등 본문 내용을 적는 영역입니다.''
{{{section|2. 본문|level=2|rows=20}}}

== 3. 여담 ==
''관련 일화·비하인드·기타 잡담을 적는 영역입니다. 없으면 비워둬도 됩니다.''
{{{section|3. 여담|level=2|rows=5}}}

'''편집 요약:''' {{{standard input|summary}}}

{{{standard input|minor edit}}} {{{standard input|watch}}}

{{{standard input|save}}} {{{standard input|preview}}} {{{standard input|changes}}} {{{standard input|cancel}}}
</includeonly>"""
    return body.replace("__FORM_TABLE__", form_table)


def save_page(site, title: str, text: str, summary: str) -> None:
    """미디어위키 페이지를 저장하고 결과를 출력한다."""
    page = site.pages[title]
    page.save(text, summary=summary)
    print(f"Saved: {title}")


def main() -> None:
    """TabletPC 틀·넘겨주기·폼 페이지를 위키에 생성한다."""
    site, _ = _connect_site()

    save_page(
        site,
        "틀:TabletPC",
        build_template_wikitext(),
        "TabletPC 틀 신규 생성",
    )
    save_page(
        site,
        "틀:태블릿PC",
        "#넘겨주기 [[틀:TabletPC]]",
        "태블릿PC → TabletPC 넘겨주기",
    )
    save_page(
        site,
        "Form:TabletPCForm",
        build_form_wikitext(),
        "TabletPCForm 폼 신규 생성 (PageForms)",
    )


if __name__ == "__main__":
    main()
