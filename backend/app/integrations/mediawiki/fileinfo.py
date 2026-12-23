"""Normalize Wiki filenames and verify actual file revisions with imageinfo. A description page
without a file revision does not pass.
"""

from __future__ import annotations

import re

import mwparserfromhell

from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError

_PREFIX_RE = re.compile(r"^\s*(?:파일|file|image|그림)\s*:\s*", re.IGNORECASE)
_MAX_BATCH = 50
_RIGHTS_FIELDS = {
    "source": re.compile(r"(?:출처|source)[^:\n]*:\s*\S", re.IGNORECASE),
    "license": re.compile(r"(?:라이선스|license|licence)[^:\n]*:\s*\S", re.IGNORECASE),
    "attribution": re.compile(r"(?:저작자|권리자|author|attribution)[^:\n]*:\s*\S", re.IGNORECASE),
}


def normalize_file_name(value: str) -> str | None:
    """Return a plain infobox filename, or None for URLs or embedded file-link syntax."""
    text = (value or "").strip()
    if not text or "://" in text or "[[" in text or "]]" in text or "|" in text:
        return None
    text = _PREFIX_RE.sub("", text).strip()
    if not text or "/" in text or "{" in text or "}" in text:
        return None
    return text


def rights_evidence(description: str | None) -> dict:
    """What a File: page documents. Thin records mean missing evidence, never missing rights."""
    text = description or ""
    found = {name: bool(pattern.search(text)) for name, pattern in _RIGHTS_FIELDS.items()}
    return {
        "status": "documented" if found["source"] and found["license"] else "insufficient",
        "source_documented": found["source"],
        "license_documented": found["license"],
        "attribution_documented": found["attribution"],
        "upload_permission": "not_determined",
    }


def read_file_pages(names: list[str]) -> dict[str, dict]:
    """Existence, rights evidence and imageinfo for up to 50 files. A missing file has
    exists=False; `file` has the same form as verify_wiki_file.
    """
    if not names:
        return {}
    if len(names) > _MAX_BATCH:
        raise ValueError("At most 50 files can be read together")
    titles = {name: f"File:{name}" for name in names}
    payload = WikiApi(timeout=30).post(
        action="query",
        titles="|".join(titles.values()),
        prop="revisions|imageinfo",
        rvprop="content",
        rvslots="main",
        iiprop="size|mime|sha1|url",
    )
    query = payload.get("query", {})
    aliases = {entry["from"]: entry["to"] for entry in query.get("normalized", [])}
    pages = {page["title"]: page for page in query.get("pages", [])}
    result = {}
    for name, title in titles.items():
        page = pages.get(aliases.get(title, title), {})
        info = (page.get("imageinfo") or [{}])[0]
        revision = (page.get("revisions") or [{}])[0]
        slot = revision.get("slots", {}).get("main", {})
        result[name] = {
            "exists": bool(not page.get("missing") and info.get("size")),
            "sha1": info.get("sha1"),
            "rights_evidence": rights_evidence(slot.get("content", revision.get("content"))),
            "file": _file_report(name, page),
        }
    return result


def _file_report(name: str, page: dict) -> dict:
    """The verification result for one queried File: page."""
    info = (page.get("imageinfo") or [{}])[0]
    if page.get("missing") or not info.get("url") or not info.get("size"):
        return {
            "status": "failed",
            "error_code": "verification_failed",
            "filename": name,
            "message": "위키에 파일 판이 없습니다.",
        }
    return {
        "status": "verified",
        "error_code": None,
        "filename": (page.get("title") or name).split(":", 1)[-1],
        "mime": info.get("mime"),
        "width": info.get("width"),
        "height": info.get("height"),
        "size": info.get("size"),
        "url": info.get("url"),
        "thumb_url": info.get("thumburl"),
    }


def verify_wiki_files(filenames: list[str]) -> dict[str, dict]:
    """verify_wiki_file for several files with one query per 50. When a batch cannot be read,
    check its files one by one so a single failure never fails the others.
    """
    wanted = {name: normalize_file_name(name) for name in filenames}
    clean = list(dict.fromkeys(name for name in wanted.values() if name))
    reports: dict[str, dict] = {}
    for start in range(0, len(clean), _MAX_BATCH):
        batch = clean[start : start + _MAX_BATCH]
        try:
            reports.update({name: page["file"] for name, page in read_file_pages(batch).items()})
        except (WikiApiError, WikiUnavailableError):
            reports.update({name: verify_wiki_file(name) for name in batch})
    return {
        name: reports[title] if title else verify_wiki_file(name) for name, title in wanted.items()
    }


def verify_wiki_file(filename: str) -> dict:
    """Verify actual file revisions, format, size and URL through the Wiki."""
    name = normalize_file_name(filename)
    if not name:
        return {"status": "failed", "error_code": "invalid_file_name", "filename": filename}
    try:
        payload = WikiApi(timeout=15).get(
            action="query",
            titles=f"File:{name}",
            prop="imageinfo",
            iiprop="size|mime|url",
            iiurlwidth=320,
        )
    except (WikiApiError, WikiUnavailableError) as exc:
        return {
            "status": "failed",
            "error_code": "verification_failed",
            "filename": name,
            "message": str(exc),
        }
    pages = payload.get("query", {}).get("pages", [])
    return _file_report(name, pages[0] if pages else {})


def _same_file(left: str | None, right: str | None) -> bool:
    """MediaWiki treats spaces and underscores as equivalent in filenames."""
    if not left or not right:
        return False
    return left.replace("_", " ") == right.replace("_", " ")


def infobox_references_file(wikitext: str, template_name: str, param: str, filename: str) -> bool:
    """Parse the final article to verify its infobox photo parameter references this file."""
    want = normalize_file_name(filename)
    target = template_name.strip().replace("_", " ").casefold()
    for template in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        name = str(template.name).strip().replace("_", " ")
        name = _PREFIX_RE.sub("", re.sub(r"^(틀|template)\s*:\s*", "", name, flags=re.I))
        if name.casefold() != target or not template.has(param):
            continue
        return _same_file(normalize_file_name(str(template.get(param).value)), want)
    return False
