"""기존 문서·틀의 dry-run 보고서. 위키를 읽기만 한다.

python -m app.products.report "문서1" "문서2" ... > ../docs/migration-dry-run.md
"""

from __future__ import annotations

import json
import sys

from app.integrations.mediawiki.revisions import get_page_snapshot
from app.policy.validate import validate_draft
from app.products.migration import dry_run, templatedata_proposal
from app.products.schema import CATEGORIES


def page_section(title: str) -> list[str]:
    snapshot = get_page_snapshot(title)
    if not snapshot.exists:
        return [f"## {title}", "", "문서가 없습니다.", ""]
    report = dry_run(snapshot.page_title, snapshot.wikitext, snapshot.revision_id)
    as_new = validate_draft(snapshot.wikitext, template_name=report["template"], image_param="사진")
    lines = [
        f"## {snapshot.page_title}",
        "",
        f"- 읽은 revision: {snapshot.revision_id} ({snapshot.revision_timestamp})",
        f"- 틀: {report['template'] or '없음'} / 범주: {report['category'] or '스키마 없음'}",
        f"- 칸 분류: {json.dumps(report['counts'], ensure_ascii=False)}",
        f"- 사진 칸: {'있음' if any(row['param'] == '사진' and row['status'] != 'empty' for row in report['params']) else '비어 있거나 없음'}",
        "",
        "| 칸 | 분류 | 값 또는 제안 |",
        "|---|---|---|",
    ]
    for row in report["params"]:
        shown = row.get("proposed") or row.get("value") or ""
        shown = json.dumps(shown, ensure_ascii=False) if isinstance(shown, dict) else str(shown)
        lines.append(f"| {row['param']} | {row['status']} | {shown.replace('|', '/')[:90]} |")
    lines += ["", "새 문서 기준 정책 검증 (이 문서를 지금 새로 만든다면):", ""]
    if not as_new["errors"] and not as_new["warnings"]:
        lines.append("- 오류·경고 없음")
    for item in as_new["errors"]:
        lines.append(f"- 오류 `{item['code']}`: {item['message']}")
    for item in as_new["warnings"]:
        lines.append(f"- 경고 `{item['code']}`: {item['message']}")
    lines.append("")
    return lines


def main(titles: list[str]) -> str:
    lines = [
        "# 기존 문서·틀 마이그레이션 dry-run",
        "",
        "읽기 전용으로 만든 보고서이다. 위키 문서와 틀은 고치지 않았다.",
        "기존 문서를 수정할 때는 이 문서들의 원래 위반은 경고로만 다루고, 편집으로 새로 생긴 위반만 막는다.",
        "",
    ]
    for title in titles:
        lines += page_section(title)
    lines += [
        "# TemplateData 개선안",
        "",
        "기존 칸 이름은 그대로 두고 설명·자료형·예시만 채운다. 적용은 별도 승인 후 한다.",
        "",
    ]
    for category in CATEGORIES:
        lines += [f"## {CATEGORIES[category]['template']}", "", "```json"]
        lines.append(
            json.dumps(templatedata_proposal(category)["params"], ensure_ascii=False, indent=2)
        )
        lines += ["```", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.write(main(sys.argv[1:]))
