"""위키 파일 이름을 정리하고 실제 파일이 있는지 imageinfo로 확인한다.

파일 설명 문서만 있고 파일 판이 없으면 확인 실패다.
"""

from __future__ import annotations

import re

import mwparserfromhell

from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError

_PREFIX_RE = re.compile(r"^\s*(?:파일|file|image|그림)\s*:\s*", re.IGNORECASE)
_RIGHTS_FIELDS = {
    "source": re.compile(r"(?:출처|source)[^:\n]*:\s*\S", re.IGNORECASE),
    "license": re.compile(r"(?:라이선스|license|licence)[^:\n]*:\s*\S", re.IGNORECASE),
    "attribution": re.compile(r"(?:저작자|권리자|author|attribution)[^:\n]*:\s*\S", re.IGNORECASE),
}


def normalize_file_name(value: str) -> str | None:
    """인포박스에 넣을 수 있는 순수 파일명. URL이나 [[파일:...]] 문법이면 None."""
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
    """Existence and rights evidence for up to 50 files. A missing file has exists=False."""
    if not names:
        return {}
    if len(names) > 50:
        raise ValueError("At most 50 files can be read together")
    titles = {name: f"File:{name}" for name in names}
    payload = WikiApi(timeout=30).post(
        action="query",
        titles="|".join(titles.values()),
        prop="revisions|imageinfo",
        rvprop="content",
        rvslots="main",
        iiprop="size|mime|sha1",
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
        }
    return result


def verify_wiki_file(filename: str) -> dict:
    """파일 판이 실제로 있는지, 형식·크기·주소를 위키에서 확인한다."""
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
    page = pages[0] if pages else {}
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


def _same_file(left: str | None, right: str | None) -> bool:
    """MediaWiki는 파일명의 공백과 밑줄을 같은 것으로 본다."""
    if not left or not right:
        return False
    return left.replace("_", " ") == right.replace("_", " ")


def infobox_references_file(wikitext: str, template_name: str, param: str, filename: str) -> bool:
    """최종 문서의 인포박스 사진 칸이 그 파일명을 가리키는지 파싱해서 확인한다."""
    want = normalize_file_name(filename)
    target = template_name.strip().replace("_", " ").casefold()
    for template in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        name = str(template.name).strip().replace("_", " ")
        name = _PREFIX_RE.sub("", re.sub(r"^(틀|template)\s*:\s*", "", name, flags=re.I))
        if name.casefold() != target or not template.has(param):
            continue
        return _same_file(normalize_file_name(str(template.get(param).value)), want)
    return False
