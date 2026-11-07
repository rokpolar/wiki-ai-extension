"""Read-only inventory of every public product infobox and its projection state.

Usage:
  cd backend
  python -m app.cli.infobox_inventory --output /tmp/infobox-inventory.json

No edit, upload, draft, or migration is performed. Each row records the wiki
revision so that a later migration plan can reject stale pages.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

import requests

from app.cli.infobox_format import report_wikitext
from app.products.schema import CATEGORIES
from app.products.wiki_record import read as read_wiki_record


class MediaWikiReadAPI:
    def __init__(self, api_url: str, timeout: float = 20):
        self.api_url = api_url
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "SFFWiki-InfoboxInventory/1.0"})

    def query(self, **params) -> dict:
        response = self.session.get(
            self.api_url,
            params={"action": "query", "format": "json", "formatversion": 2, **params},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            raise RuntimeError(f"MediaWiki API error: {payload['error']}")
        return payload

    def transclusions(self, template: str):
        cursor = None
        while True:
            params = {
                "list": "embeddedin",
                "eititle": f"Template:{template}",
                "einamespace": 0,
                "eilimit": "max",
            }
            if cursor:
                params["eicontinue"] = cursor
            result = self.query(**params)
            yield from result.get("query", {}).get("embeddedin", [])
            cursor = result.get("continue", {}).get("eicontinue")
            if not cursor:
                return

    def fetch_pages(self, titles: list[str]) -> dict[str, dict]:
        if not titles:
            return {}
        result = self.query(
            prop="revisions",
            rvprop="ids|content",
            rvslots="main",
            titles="|".join(titles),
        )
        return {
            page["title"]: page for page in result.get("query", {}).get("pages", [])
        }


def enumerate_product_pages(
    api, categories=None, max_pages: int | None = None
) -> list[dict]:
    categories = CATEGORIES if categories is None else categories
    found = {}
    for category, info in categories.items():
        for page in api.transclusions(info["template"]):
            page_id = page["pageid"]
            if page_id not in found:
                found[page_id] = {
                    "page_id": page_id,
                    "page_title": page["title"],
                    "templates": [],
                    "categories": [],
                }
            if info["template"] not in found[page_id]["templates"]:
                found[page_id]["templates"].append(info["template"])
                found[page_id]["categories"].append(category)
    rows = sorted(
        found.values(), key=lambda row: (row["page_title"].casefold(), row["page_id"])
    )
    return rows[:max_pages] if max_pages is not None else rows


def _explicit_status(infobox: dict, record: dict) -> str:
    value = infobox.get("문서 상태", "").strip().casefold()
    if value:
        return value
    # Do not infer test/production from a title that contains 'Test'.
    data = infobox.get("정규화 사양", "")
    match = re.search(r"<nowiki>(.*?)</nowiki>", data, flags=re.I | re.S)
    if match:
        data = match.group(1)
    try:
        parsed = json.loads(data)
    except (ValueError, TypeError):
        parsed = {}
    if isinstance(parsed, dict) and parsed.get("document_status"):
        return str(parsed["document_status"]).casefold()
    return "unspecified"


def _has_known_sources(value: dict, valid_sources: set[str]) -> bool:
    ids = value.get("source_ids")
    return (
        isinstance(ids, list)
        and bool(ids)
        and all(
            isinstance(source_id, str) and source_id in valid_sources for source_id in ids
        )
    )


def analyze_page(page: dict, entry: dict) -> dict:
    row = {
        "page_id": entry["page_id"],
        "page_title": entry["page_title"],
        "templates": entry["templates"],
        "categories": entry["categories"],
        "wiki_revision_id": None,
        "status": "unclassified",
        "projection_valid": False,
        "unresolved_fields": [],
        "format_only_count": 0,
        "source_count": 0,
        "source_linked_field_count": 0,
        "asserted_field_count": 0,
        "field_count": 0,
        "document_status": "unspecified",
        "review_test_title": bool(
            re.match(r"^(?:test|테스트|시험)", entry["page_title"], re.I)
        ),
    }
    if page.get("missing") or not page.get("revisions"):
        row["status"] = "missing_page_or_revision"
        return row
    if len(entry["categories"]) != 1:
        row["status"] = "multiple_product_templates"
        return row
    revision = page["revisions"][0]
    row["wiki_revision_id"] = revision.get("revid")
    wikitext = revision.get("slots", {}).get("main", {}).get("content", "")
    if not isinstance(wikitext, str):
        row["status"] = "missing_wikitext"
        return row
    category = entry["categories"][0]
    try:
        identity = {
            "category": category,
            "manufacturer": "",
            "model": entry["page_title"],
        }
        result = read_wiki_record(
            SimpleNamespace(wikitext=wikitext, revision_id=row["wiki_revision_id"]),
            identity,
        )
        infobox = result["infobox_fields"]
        record = result["record"]
        row["projection_valid"] = bool(result["projection_valid"])
        row["document_status"] = _explicit_status(infobox, record)
        row["has_embedded_record"] = bool(infobox.get("정규화 사양", "").strip())
        row["unresolved_fields"] = sorted(
            {item["field"] for item in result.get("unresolved_fields", [])}
        )
        fields = record.get("fields", {})
        sources = record.get("sources", [])
        valid_sources = {
            source["source_id"]
            for source in sources
            if isinstance(source, dict) and source.get("source_id")
        }
        row["source_count"] = len(valid_sources)
        row["field_count"] = len(fields)
        asserted = [
            value
            for value in fields.values()
            if isinstance(value, dict) and not value.get("state")
        ]
        row["asserted_field_count"] = len(asserted)
        # This is a reference-integrity check, not verification of source claims.
        # Every asserted root field must reference at least one known source ID.
        row["source_linked_field_count"] = sum(
            _has_known_sources(value, valid_sources) for value in asserted
        )
        format_report = report_wikitext(
            entry["page_title"], wikitext, row["wiki_revision_id"]
        )
        row["format_only_count"] = format_report.get("counts", {}).get("format_only", 0)
        if row["projection_valid"]:
            row["status"] = "valid_projection"
        elif row["has_embedded_record"]:
            row["status"] = "stale_or_invalid_projection"
        else:
            row["status"] = "legacy_without_projection"
        row["agent_ready_candidate"] = (
            row["projection_valid"]
            and row["asserted_field_count"] > 0
            and row["source_linked_field_count"] == row["asserted_field_count"]
            and row["document_status"] == "production"
            and not row["review_test_title"]
        )
    except Exception as exc:
        row["status"] = "audit_error"
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


def scan(api, *, categories=None, max_pages=None, batch_size: int = 20) -> dict:
    if batch_size < 1 or batch_size > 50:
        raise ValueError("batch_size must be between 1 and 50")
    entries = enumerate_product_pages(api, categories=categories, max_pages=max_pages)
    rows = []
    for i in range(0, len(entries), batch_size):
        batch = entries[i : i + batch_size]
        by_title = api.fetch_pages([entry["page_title"] for entry in batch])
        for entry in batch:
            rows.append(
                analyze_page(by_title.get(entry["page_title"], {"missing": True}), entry)
            )
    counts = Counter(row["status"] for row in rows)
    by_category = defaultdict(Counter)
    for row in rows:
        for category in row["categories"]:
            by_category[category][row["status"]] += 1
    return {
        "report_type": "sffwiki_infobox_readonly_inventory",
        "scope": "Public namespace 0 pages transcluding product templates",
        "writes": "none",
        "total_pages": len(rows),
        "counts": dict(sorted(counts.items())),
        "by_category": {
            key: dict(sorted(value.items()))
            for key, value in sorted(by_category.items())
        },
        "agent_ready_candidates": sum(
            bool(row.get("agent_ready_candidate")) for row in rows
        ),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="https://sffwiki.org/api.php")
    parser.add_argument("--output", default="-", help="JSON path, or - for stdout")
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=20)
    args = parser.parse_args()
    if args.max_pages is not None and args.max_pages < 1:
        parser.error("--max-pages must be positive")
    report = scan(
        MediaWikiReadAPI(args.api_url),
        max_pages=args.max_pages,
        batch_size=args.batch_size,
    )
    encoded = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output == "-":
        print(encoded, end="")
    else:
        Path(args.output).write_text(encoded, encoding="utf-8")


if __name__ == "__main__":
    main()
