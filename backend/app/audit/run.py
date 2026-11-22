"""Run the audit over a page set. A page that cannot be read is reported, never passed."""

from collections import defaultdict
from typing import Any

from app.audit.catalog import GROUPS, SEVERITY_WEIGHT
from app.audit.checks import (
    CHECKS,
    NotApplicable,
    NotChecked,
    Page,
    inspect,
    issue,
    research_gaps,
    skeleton,
    source_urls,
)
from app.audit.links import check_urls
from app.core.errors import AppError
from app.core.hashing import sha256_text
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.fileinfo import normalize_file_name, read_file_pages
from app.integrations.mediawiki.pages import list_main_titles, read_pages_for_audit
from app.products.normalize import identity_key
from app.products.schema import CATEGORIES

_BATCH = 50
_SHARED_SOURCE_PAGES = 5
_REPEATED_BODY_PAGES = 5
_READ_ERRORS = (WikiApiError, WikiUnavailableError)
_NOT_GAPS = {"not_requested", "needs_visual_review"}
_OPTIONAL_READS = {"categories": "structure", "images": "images", "extlinks": "sources"}


def fingerprint(page_id, code, target):
    return sha256_text(f"{page_id}|{code}|{target}")[:16]


def _read(titles):
    """Return (pages, failures). One failed batch leaves its titles unchecked, not skipped."""
    pages, failures = {}, {}
    for start in range(0, len(titles), _BATCH):
        chunk = titles[start : start + _BATCH]
        try:
            pages.update(read_pages_for_audit(chunk))
        except _READ_ERRORS as exc:
            failures.update(dict.fromkeys(chunk, type(exc).__name__))
    return pages, failures


def _attach_files(pages):
    names = sorted(
        {
            name
            for page in pages
            for shown in page.shown
            if (name := normalize_file_name(shown.get("사진", "")))
        }
    )
    files = {}
    for start in range(0, len(names), _BATCH):
        try:
            files.update(read_file_pages(names[start : start + _BATCH]))
        except _READ_ERRORS:
            continue
    for page in pages:
        page.files = files


def _attach_links(pages):
    urls = [url for page in pages if page.kind == "product" for url in source_urls(page)]
    links = check_urls(urls)
    for page in pages:
        page.links = links


def _shared_sources(pages):
    users = defaultdict(list)
    for page in pages:
        if page.kind == "product":
            for source in (page.spec or {}).get("sources") or []:
                if isinstance(source, dict) and source.get("url"):
                    users[source["url"]].append(page)
    for url, sharing in users.items():
        if len(sharing) >= _SHARED_SOURCE_PAGES:
            for page in sharing:
                yield (
                    page,
                    "sources",
                    issue(
                        "SOURCE_SHARED_ACROSS_MODELS",
                        field=url,
                        evidence=f"같은 URL을 쓰는 문서 {len(sharing)}건",
                    ),
                )


def _repeated_bodies(pages):
    groups = defaultdict(list)
    for page in pages:
        if page.kind == "product" and (text := skeleton(page)):
            groups[page.category, text].append(page)
    for (_category, text), group in groups.items():
        if len(group) >= _REPEATED_BODY_PAGES:
            for page in group:
                yield (
                    page,
                    "body",
                    issue(
                        "BODY_REPEATED_SKELETON",
                        field="body",
                        evidence=f"같은 문장 골격 {len(group)}건: {text[:80]}",
                    ),
                )


def _duplicates(pages):
    groups = defaultdict(list)
    for page in pages:
        if page.kind == "product":
            groups[identity_key(page.title)].append(page)
    for group in groups.values():
        if len(group) > 1:
            titles = [page.title for page in group]
            for page in group:
                yield (
                    page,
                    "structure",
                    issue("DUPLICATE_PAGE", field="title", evidence=f"같은 제품 식별자: {titles}"),
                )


def _audit_page(page, extra):
    checks: dict[str, Any] = {}
    found: dict[str, Any] = {}
    unread = {_OPTIONAL_READS[name]: name for name in page.data["incomplete"]}
    for group in GROUPS:
        if group in unread:
            # Absent data from a partial read proves nothing, so the check does not run.
            checks[group] = {"status": "not_checked", "reason": f"incomplete_read:{unread[group]}"}
            continue
        try:
            issues = CHECKS[group](page) + extra.get(group, [])
            checks[group] = {"status": "issue" if issues else "ok"}
        except NotApplicable:
            issues = []
            checks[group] = {"status": "not_applicable"}
        except NotChecked as exc:
            issues = []
            checks[group] = {"status": "not_checked", "reason": str(exc)}
        except Exception as exc:  # noqa: BLE001 - one broken check must not hide the others
            issues = []
            checks[group] = {
                "status": "not_checked",
                "reason": f"check_failed:{type(exc).__name__}",
            }
        for item in issues:
            key = fingerprint(page.data["page_id"], item["issue_code"], item["field"])
            found.setdefault(key, {**item, "fingerprint": key})
    return checks, list(found.values())


def _status(page, checks, issues):
    if page.kind == "test":
        return "excluded"
    if page.kind == "unreadable_infobox":
        return "not_checked"
    if any(item["severity"] != "info" for item in issues):
        return "issues"
    if page.kind == "general":
        return "not_applicable"
    gaps = [
        c
        for c in checks.values()
        if c["status"] == "not_checked" and c.get("reason") not in _NOT_GAPS
    ]
    return "passed_with_gaps" if gaps else "passed"


def _page_row(page, checks, issues):
    return {
        "page_title": page.title,
        "page_id": page.data["page_id"],
        "revision_id": page.data["revision_id"],
        "revision_timestamp": page.data["revision_timestamp"],
        "category": page.category,
        "page_kind": page.kind,
        "status": _status(page, checks, issues),
        "checks": checks,
        "priority_score": sum(SEVERITY_WEIGHT[item["severity"]] for item in issues),
        "research": research_gaps(page),
    }


def _unread_row(title, reason):
    return {
        "page_title": title,
        "page_id": None,
        "revision_id": None,
        "revision_timestamp": None,
        "category": None,
        "page_kind": "unknown",
        "status": "not_checked",
        "checks": {group: {"status": "not_checked", "reason": reason} for group in GROUPS},
        "priority_score": 0,
        "research": {},
    }


def select_titles(titles=None, category="", offset=0, limit=None):
    """Explicit titles win. A category has to be read first, so it is applied after reading."""
    if category and category not in CATEGORIES:
        raise AppError("invalid_category")
    chosen = [t.strip() for t in titles or [] if t.strip()] or list_main_titles()
    return chosen if category else chosen[offset : None if limit is None else offset + limit]


def audit(titles=None, *, category="", offset=0, limit=None, check_sources=False):
    """Audit pages and return page rows plus flat issues in a stable order."""
    chosen = select_titles(titles, category, offset, limit)
    raw, failures = _read(chosen)
    rows = [_unread_row(title, reason) for title, reason in failures.items()]
    pages: list[Page] = []
    for title in chosen:
        data = raw.get(title)
        if title in failures:
            continue
        if data is None:
            rows.append(_unread_row(title, "page_missing"))
        elif "revision" in data["incomplete"]:
            rows.append(_unread_row(data["page_title"], "revision_unreadable"))
        else:
            pages.append(inspect(data))
    if category:
        pages = [page for page in pages if page.category == category]
        pages.sort(key=lambda page: page.title)
        pages = pages[offset : None if limit is None else offset + limit]
    _attach_files(pages)
    if check_sources:
        _attach_links(pages)
    extra: defaultdict[str, defaultdict[str, list]] = defaultdict(lambda: defaultdict(list))
    for producer in (_shared_sources, _repeated_bodies, _duplicates):
        for page, group, item in producer(pages):
            extra[page.title][group].append(item)
    issues: list[dict] = []
    for page in pages:
        checks, found = _audit_page(page, extra[page.title])
        rows.append(_page_row(page, checks, found))
        issues.extend(
            {
                "page_title": page.title,
                "page_id": page.data["page_id"],
                "revision_id": page.data["revision_id"],
                **item,
            }
            for item in found
        )
    rows.sort(key=lambda row: (-row["priority_score"], row["page_title"]))
    issues.sort(key=lambda row: (row["page_title"], row["issue_code"], row["field"]))
    return rows, issues
