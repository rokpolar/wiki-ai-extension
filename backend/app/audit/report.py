"""Stable JSON and readable reports. Run metadata stays apart from the compared findings."""

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime

from app.core.config import settings
from app.core.versions import (
    EDITORIAL_POLICY_VERSION,
    PRODUCT_SCHEMA_VERSION,
    SERVER_VERSION,
)

_TOP_PAGES = 30


def findings_hash(pages, issues):
    payload = json.dumps(
        {"pages": pages, "issues": issues}, ensure_ascii=False, sort_keys=True
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def summarize(pages, issues):
    severities = Counter(item["severity"] for item in issues)
    high = {i["page_title"] for i in issues if i["severity"] == "high"}
    medium = {i["page_title"] for i in issues if i["severity"] == "medium"} - high
    coverage = Counter(
        (group, check["status"]) for page in pages for group, check in page["checks"].items()
    )
    return {
        "scanned": len(pages),
        "high_priority": len(high),
        "medium_priority": len(medium),
        "by_status": dict(sorted(Counter(p["status"] for p in pages).items())),
        "by_kind": dict(sorted(Counter(p["page_kind"] for p in pages).items())),
        "by_severity": dict(sorted(severities.items())),
        "by_code": dict(Counter(i["issue_code"] for i in issues).most_common()),
        "coverage": {
            f"{group}.{status}": count for (group, status), count in sorted(coverage.items())
        },
    }


def build(pages, issues, *, scope):
    now = datetime.now(UTC)
    digest = findings_hash(pages, issues)
    return {
        "run_id": f"audit-{now:%Y%m%dT%H%M%SZ}-{digest[:8]}",
        "generated_at": now.isoformat(timespec="seconds"),
        "writes": "none",
        "wiki": settings.MW_PUBLIC_URL or settings.MW_SITE_URL,
        "versions": {
            "editorial_policy": EDITORIAL_POLICY_VERSION,
            "product_schema": PRODUCT_SCHEMA_VERSION,
            "server": SERVER_VERSION,
        },
        "scope": scope,
        "findings_hash": digest,
        "summary": summarize(pages, issues),
        "pages": pages,
        "issues": issues,
    }


def compare(report, previous):
    """Issues are matched by page, code and field, so a new revision does not reopen one."""
    current = {item["fingerprint"]: item for item in report["issues"]}
    earlier = {item["fingerprint"]: item for item in previous["issues"]}
    pick = lambda items, keys: [items[key] for key in sorted(keys)]  # noqa: E731
    return {
        "compared_to": previous["run_id"],
        "new": pick(current, current.keys() - earlier.keys()),
        "resolved": pick(earlier, earlier.keys() - current.keys()),
        "unchanged": len(current.keys() & earlier.keys()),
    }


def _table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |" for row in rows]
    return lines


def to_markdown(report):
    summary = report["summary"]
    lines = [
        f"# 문서 품질 감사 {report['run_id']}",
        "",
        f"- 범위: {json.dumps(report['scope'], ensure_ascii=False)}",
        f"- 정책 {report['versions']['editorial_policy']}, "
        f"스키마 {report['versions']['product_schema']}, 서버 {report['versions']['server']}",
        f"- 검사 문서 {summary['scanned']}건, 높음 {summary['high_priority']}건, "
        f"중간 {summary['medium_priority']}건",
        "- `not_checked`는 문제가 없다는 뜻이 아니라 검사하지 못했다는 뜻이다.",
        "",
        "## 문서 상태",
        "",
        *_table(["상태", "문서"], summary["by_status"].items()),
        "",
        "## 문제 코드",
        "",
        *_table(["코드", "건수"], summary["by_code"].items()),
        "",
        f"## 우선순위 상위 {_TOP_PAGES}건",
        "",
    ]
    ranked = [p for p in report["pages"] if p["priority_score"] > 0][:_TOP_PAGES]
    by_page = {}
    for item in report["issues"]:
        by_page.setdefault(item["page_title"], []).append(item["issue_code"])
    lines += _table(
        ["문서", "revision", "점수", "주요 문제"],
        [
            (
                p["page_title"],
                p["revision_id"],
                p["priority_score"],
                ", ".join(sorted(set(by_page.get(p["page_title"], [])))[:5]),
            )
            for p in ranked
        ],
    )
    unchecked = [p for p in report["pages"] if p["status"] in {"not_checked", "passed_with_gaps"}]
    if unchecked:
        lines += ["", "## 검사하지 못한 문서", ""]
        lines += _table(
            ["문서", "상태", "사유"],
            [
                (
                    p["page_title"],
                    p["status"],
                    ", ".join(
                        sorted(
                            {
                                f"{g}:{c.get('reason')}"
                                for g, c in p["checks"].items()
                                if c["status"] == "not_checked"
                            }
                        )
                    ),
                )
                for p in unchecked
            ],
        )
    if diff := report.get("diff"):
        lines += [
            "",
            "## 이전 감사와 비교",
            "",
            f"- 기준 {diff['compared_to']}: 새 문제 {len(diff['new'])}건, "
            f"해결 {len(diff['resolved'])}건, 유지 {diff['unchanged']}건",
        ]
    return "\n".join(lines) + "\n"
