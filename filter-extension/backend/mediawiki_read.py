"""읽기 전용 MediaWiki API 클라이언트.

filter-extension은 위키를 절대 수정하지 않는다(편집·업로드·로그인 없음).
maxlag·배치·continue 처리로 예의 있게 호출한다.
"""

from __future__ import annotations

import time
from urllib.parse import quote, urljoin, urlparse

import requests

from config import settings


class IncompleteWikiResponse(RuntimeError):
    code = "WIKI_INCOMPLETE"

    def __init__(self, reason):
        super().__init__(f"{self.code}: {reason}")


def _api_url() -> str:
    """MW_SITE_URL 기준 api.php 절대 URL."""
    base = settings.MW_SITE_URL
    if not base.endswith("/"):
        base += "/"
    return urljoin(base, "api.php")


_session = requests.Session()
_session.headers.update({"User-Agent": settings.HTTP_USER_AGENT})


def _api_get(params: dict, *, _retries: int = 3) -> dict:
    """format=json + maxlag으로 GET 호출. maxlag 시 재시도."""
    query = {**params, "format": "json", "maxlag": settings.API_MAXLAG}
    for attempt in range(_retries):
        resp = _session.get(_api_url(), params=query, timeout=settings.REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise RuntimeError("Invalid MediaWiki API response")
        err = data.get("error", {})
        if err.get("code") == "maxlag" and attempt < _retries - 1:
            time.sleep(min(5, settings.API_MAXLAG) * (attempt + 1))
            continue
        if err:
            raise RuntimeError(f"MediaWiki API error: {err.get('code', 'unknown')}")
        if not isinstance(data, dict) or not any(
            key in data for key in ("query", "pages", "cargoquery")
        ):
            raise RuntimeError("Incomplete MediaWiki API response")
        return data
    raise RuntimeError("MediaWiki retry limit exhausted")


def _paged(params: dict, container_key: str, continue_keys: list[str], limit: int):
    """list= 계열 API의 continue를 처리하며 항목을 누적 반환한다."""
    out: list[dict] = []
    cont: dict = {}
    seen_continuations = set()
    while len(out) < limit:
        data = _api_get({**params, **cont})
        query = data.get("query", {})
        if not isinstance(query, dict) or not isinstance(
            query.get(container_key), list
        ):
            raise RuntimeError("Incomplete MediaWiki list response")
        out.extend(query[container_key])
        cont_block = data.get("continue")
        if len(out) > limit or (len(out) >= limit and cont_block):
            raise IncompleteWikiResponse(
                f"{container_key} limit {limit} reached before the complete list was read"
            )
        if not cont_block:
            break
        cont = {k: cont_block[k] for k in continue_keys if k in cont_block}
        if not cont:
            cont = dict(cont_block)
        token = tuple(sorted(cont.items()))
        if token in seen_continuations:
            raise RuntimeError("Repeated MediaWiki continuation")
        seen_continuations.add(token)
    return out[:limit]


def _strip_ns(title: str) -> str:
    return title.split(":", 1)[1] if ":" in title else title


def normalize_filename(name: str) -> str:
    """파일명을 MediaWiki 표준형(밑줄→공백, 첫 글자 대문자)으로 정규화한다."""
    s = (name or "").strip().lstrip(":")
    if s.lower().startswith("file:"):
        s = s.split(":", 1)[1]
    if s.lower().startswith("파일:"):
        s = s.split(":", 1)[1]
    s = s.replace("_", " ").strip()
    if not s:
        return ""
    return s[0].upper() + s[1:]


def _localize(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("ko", "ko-kr", "en", "en-us"):
            if value.get(key):
                return value[key]
        for v in value.values():
            if isinstance(v, str) and v:
                return v
    return ""


# ---------------------------------------------------------------------------
# 틀 / TemplateData
# ---------------------------------------------------------------------------


def list_all_template_names(limit: int = 1000) -> list[str]:
    """틀 네임스페이스(ns=10) 비리다이렉트 틀 이름 목록."""
    if settings.is_mediawiki_mock:
        return []
    pages = _paged(
        {
            "action": "query",
            "list": "allpages",
            "apnamespace": 10,
            "aplimit": 500,
            "apfilterredir": "nonredirects",
        },
        "allpages",
        ["apcontinue"],
        limit,
    )
    return sorted({_strip_ns(p["title"]) for p in pages}, key=str.casefold)


def get_template_data(template_name: str) -> dict | None:
    """TemplateData(파라미터 정의)를 조회한다. 없으면 None."""
    if settings.is_mediawiki_mock:
        return None
    title = template_name if ":" in template_name else f"Template:{template_name}"
    data = _api_get(
        {
            "action": "templatedata",
            "titles": title,
            "redirects": 1,
            "includeMissingTitles": 1,
        }
    )
    pages = data.get("pages")
    if not isinstance(pages, dict) or not pages:
        raise RuntimeError("Incomplete TemplateData response")
    page = next(iter(pages.values()))
    if page.get("missing") or not page.get("params"):
        return None
    params: dict[str, dict] = {}
    for name, p in page["params"].items():
        params[name] = {
            "label": _localize(p.get("label")),
            "description": _localize(p.get("description")),
            "required": bool(p.get("required")),
            "suggested": bool(p.get("suggested")),
            "type": p.get("type") or "unknown",
            "aliases": p.get("aliases", []),
        }
    return {
        "description": _localize(page.get("description")),
        "params": params,
        "param_order": page.get("paramOrder") or list(params.keys()),
    }


def get_template_redirect_names(template_name: str) -> set[str]:
    """해당 틀을 가리키는 리다이렉트(별칭) 틀 이름 집합."""
    if settings.is_mediawiki_mock:
        return set()
    data = _api_get(
        {
            "action": "query",
            "prop": "redirects",
            "titles": f"Template:{template_name}",
            "rdlimit": 500,
        }
    )
    if data.get("continue"):
        raise IncompleteWikiResponse("Template redirect list has unread continuation")
    names: set[str] = set()
    pages = data.get("query", {}).get("pages")
    if not isinstance(pages, dict) or not pages:
        raise RuntimeError("Incomplete template redirects response")
    for page in pages.values():
        for rd in page.get("redirects", []) or []:
            names.add(_strip_ns(rd["title"]))
    return names


def count_ns0_transclusions(template_name: str, cap: int = 5) -> int:
    """ns0에서 이 틀을 transclude하는 문서 수(최대 cap까지만 확인)."""
    if settings.is_mediawiki_mock:
        return 0
    data = _api_get(
        {
            "action": "query",
            "list": "embeddedin",
            "eititle": f"Template:{template_name}",
            "einamespace": 0,
            "eilimit": cap,
        }
    )
    values = data.get("query", {}).get("embeddedin")
    if not isinstance(values, list):
        raise RuntimeError("Incomplete transclusion response")
    return len(values)


def list_pages_using_template(template_name: str, limit: int) -> list[str]:
    """이 틀을 transclude하는 ns0 문서 제목 목록."""
    if settings.is_mediawiki_mock:
        return []
    if settings.CARGO_PRODUCT_INDEX:
        # Cargo supplies candidates, never facts. Current page text below remains
        # authoritative, including when Cargo jobs lag behind a manual wiki edit.
        if any(c in template_name for c in "'\";\\\n\r"):
            raise ValueError("invalid_template_name")
        titles, offset = [], 0
        while True:
            data = _api_get(
                {
                    "action": "cargoquery",
                    "tables": "SFFProductIndex=I",
                    "fields": "I._pageName=title",
                    "where": f"I.Template='{template_name}' AND I._pageNamespace=0",
                    "order_by": "I._pageName",
                    "limit": 500,
                    "offset": offset,
                }
            )
            rows = data["cargoquery"]
            if not isinstance(rows, list):
                raise RuntimeError("Incomplete Cargo response")
            titles.extend(row["title"]["title"] for row in rows)
            if len(titles) > limit or len(titles) >= limit and len(rows) == 500:
                raise IncompleteWikiResponse("Cargo page limit reached")
            if len(rows) < 500:
                break
            offset += 500
    pages = _paged(
        {
            "action": "query",
            "list": "embeddedin",
            "eititle": f"Template:{template_name}",
            "einamespace": 0,
            "eilimit": 500,
        },
        "embeddedin",
        ["eicontinue"],
        limit,
    )
    native_titles = [p["title"] for p in pages if p.get("ns", 0) == 0]
    # Keep newly published pages visible while Cargo jobs are pending.
    combined = sorted(
        set((titles if settings.CARGO_PRODUCT_INDEX else []) + native_titles)
    )
    if len(combined) > limit:
        raise IncompleteWikiResponse("Combined product page limit reached")
    return combined


# ---------------------------------------------------------------------------
# 문서 내용 / 이미지
# ---------------------------------------------------------------------------


def fetch_wikitext_batch(titles: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """문서 제목 → (wikitext 맵, PageImages 썸네일 맵) (50개씩 배치).

    PageImages 썸네일은 인포박스 `사진` 필드가 비었을 때의 폴백이다.
    """
    if settings.is_mediawiki_mock or not titles:
        return {}, {}
    wikitext: dict[str, str] = {}
    thumbs: dict[str, str] = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i : i + 50]
        data = _api_get(
            {
                "action": "query",
                "prop": "revisions|pageimages",
                "rvslots": "main",
                "rvprop": "content",
                "piprop": "thumbnail",
                "pithumbsize": settings.THUMB_WIDTH,
                "titles": "|".join(chunk),
            }
        )
        pages = data.get("query", {}).get("pages")
        if not isinstance(pages, dict) or not pages:
            raise RuntimeError("Incomplete page batch")
        seen = set()
        for page in pages.values():
            seen.add(page.get("title"))
            if "missing" in page:
                raise RuntimeError("Page disappeared during filter build")
            if page.get("ns", 0) != 0:
                continue
            revs = page.get("revisions")
            if revs:
                slot = revs[0].get("slots", {}).get("main", {})
                text = slot["*"] if "*" in slot else revs[0].get("*")
                if text is not None:
                    wikitext[page["title"]] = text
            if page.get("title") not in wikitext:
                raise RuntimeError("Partial revision batch")
            thumb = page.get("thumbnail", {}).get("source")
            if thumb:
                thumbs[page["title"]] = thumb
        # Normalize API title aliases before checking batch completeness.
        for mapping in data.get("query", {}).get("normalized", []):
            if mapping.get("to") in wikitext:
                wikitext[mapping["from"]] = wikitext[mapping["to"]]
                seen.add(mapping["from"])
        if not set(chunk).issubset(seen):
            raise RuntimeError("Partial page batch")
    return wikitext, thumbs


def resolve_thumb_urls(filenames: list[str]) -> dict[str, str]:
    """파일명(File: 제외) → 썸네일 URL (imageinfo, 50개씩 배치)."""
    if settings.is_mediawiki_mock or not filenames:
        return {}
    titles = [f"File:{f}" for f in filenames if f]
    out: dict[str, str] = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i : i + 50]
        data = _api_get(
            {
                "action": "query",
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": settings.THUMB_WIDTH,
                "titles": "|".join(chunk),
            }
        )
        pages = data.get("query", {}).get("pages")
        if not isinstance(pages, dict) or not pages:
            raise RuntimeError("Incomplete thumbnail response")
        for page in pages.values():
            if "missing" in page:
                continue
            info = (page.get("imageinfo") or [{}])[0]
            url = info.get("thumburl") or info.get("url")
            if url:
                out[normalize_filename(_strip_ns(page["title"]))] = url
    return out


def build_page_url(title: str) -> str:
    """문서 보기 공개 URL."""
    base = settings.public_url
    if not base.endswith("/"):
        base += "/"
    parsed = urlparse(base)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}index.php?title={quote(title.replace(' ', '_'))}"
