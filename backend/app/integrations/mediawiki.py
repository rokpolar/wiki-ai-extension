"""미디어위키 API 클라이언트 — 문서 조회·저장, 파일 업로드, TemplateData 조회.

저장 계열 함수(upload_to_mediawiki / upload_wikitext_page / save_existing_page)는
모두 같은 세 갈래로 끝난다.

1. mock 모드         → 실제 호출 없이 mock 결과
2. 위키 세션 있음    → 사용자 권한으로 저장하고 저장 결과
3. 위키 세션 없음    → 저장하지 않고 편집 화면 링크가 담긴 초안 결과

이 세 결과 모양은 아래 `_mock_result` / `_saved_result` / `_login_required_result`로 모아 두었다.
"""

import base64
import io
import re
import time
import unicodedata
from urllib.parse import ParseResult, quote, urlparse

import mwclient
import mwclient.errors
import requests

from app.content.wikitext import generate_wikitext
from app.core.config import settings
from app.services.auth import wiki_api_url

LOGIN_REQUIRED_MESSAGE = "위키 로그인이 필요합니다. 편집 화면에서 검토 후 저장하세요."


class PageConflictError(Exception):
    """페이지 제목 충돌 시 발생하는 예외."""

    pass


# ─── 사이트 접속 ────────────────────────────────────────────────────────────


def _wiki_parsed_url() -> ParseResult:
    """설정의 미디어위키 사이트 URL을 파싱해 반환합니다."""
    return urlparse(settings.MW_SITE_URL)


def _script_path(parsed_url: ParseResult) -> str:
    """mwclient가 요구하는, 슬래시로 끝나는 스크립트 경로를 반환합니다."""
    path = parsed_url.path
    return path if path.endswith("/") else path + "/"


def _connect_site_readonly() -> tuple[mwclient.Site, ParseResult]:
    """로그인 없이 읽기 전용 미디어위키 API에 연결합니다."""
    parsed_url = _wiki_parsed_url()
    site = mwclient.Site(
        parsed_url.netloc,
        path=_script_path(parsed_url),
        scheme=parsed_url.scheme,
    )
    return site, parsed_url


def _connect_site_with_cookies(wiki_cookies: dict) -> tuple[mwclient.Site, ParseResult]:
    """위키 세션 쿠키로 인증된 미디어위키 사이트에 연결합니다."""
    parsed_url = _wiki_parsed_url()
    refreshed = _refresh_wiki_cookies(wiki_cookies)

    site = mwclient.Site(
        parsed_url.netloc,
        path=_script_path(parsed_url),
        scheme=parsed_url.scheme,
        do_init=False,
    )
    site.connection.cookies.update(refreshed)
    site.site_init()
    _assert_can_edit(site)
    return site, parsed_url


def _refresh_wiki_cookies(wiki_cookies: dict) -> dict:
    """브라우저/Redis에 저장된 위키 쿠키를 API로 검증·갱신하고 중복을 제거합니다."""
    session = requests.Session()
    session.cookies.update(wiki_cookies)
    response = session.get(
        wiki_api_url(),
        params={"action": "query", "meta": "userinfo", "format": "json"},
        timeout=10,
    )
    response.raise_for_status()
    userinfo = response.json().get("query", {}).get("userinfo", {})
    if userinfo.get("anon") or not userinfo.get("name"):
        raise PermissionError("위키 세션이 만료되었습니다. 다시 로그인하세요.")
    return requests.utils.dict_from_cookiejar(session.cookies)


def _assert_can_edit(site: mwclient.Site) -> None:
    """로그인·편집 권한이 있는지 확인하고 없으면 PermissionError를 발생시킵니다."""
    if not site.logged_in:
        raise PermissionError("위키에 로그인되지 않았습니다. AI extension에서 다시 로그인하세요.")
    result = site.get("query", meta="userinfo", uiprop="rights")
    rights = result.get("query", {}).get("userinfo", {}).get("rights", [])
    if "edit" not in rights:
        raise PermissionError(
            "위키 편집 권한이 없습니다. 편집 권한이 있는 계정으로 다시 로그인하세요."
        )


# ─── URL 만들기 ─────────────────────────────────────────────────────────────


def _public_base_url(parsed_url: ParseResult) -> tuple[str, str, str]:
    """공개 접근용 위키 URL의 scheme, host, path를 반환합니다."""
    if not settings.MW_PUBLIC_URL:
        return parsed_url.scheme, parsed_url.netloc, _script_path(parsed_url)

    public = urlparse(settings.MW_PUBLIC_URL)
    return public.scheme or parsed_url.scheme, public.netloc, _script_path(public)


def _build_page_url(parsed_url: ParseResult, title: str) -> str:
    """문서 제목으로 위키 문서 보기 URL을 만듭니다."""
    scheme, host, path = _public_base_url(parsed_url)
    return f"{scheme}://{host}{path}index.php?title={quote(title.replace(' ', '_'))}"


def _build_edit_url(parsed_url: ParseResult, title: str) -> str:
    """문서 제목으로 위키 편집 화면 URL을 만듭니다."""
    return f"{_build_page_url(parsed_url, title)}&action=edit"


def _mock_page_url(title: str) -> str:
    """mock 모드에서 쓰는 가짜 문서 URL을 만듭니다."""
    return f"http://mock-wiki-url.local/wiki/{quote(title.replace(' ', '_'))}"


# ─── 저장 결과 모양 ─────────────────────────────────────────────────────────


def _mock_result(page_title: str, wikitext: str) -> dict:
    """mock 모드 결과 — 실제 위키에는 아무것도 쓰지 않았음을 나타냅니다."""
    return {
        "page_title": page_title,
        "wikitext": wikitext,
        "url": _mock_page_url(page_title),
        "mock": True,
        "draft": True,
        "saved": False,
    }


def _saved_result(parsed_url: ParseResult, page_title: str, wikitext: str) -> dict:
    """사용자 세션으로 위키에 저장을 마쳤을 때의 결과입니다."""
    return {
        "page_title": page_title,
        "wikitext": wikitext,
        "url": _build_page_url(parsed_url, page_title),
        "mock": False,
        "draft": False,
        "saved": True,
    }


def _login_required_result(
    parsed_url: ParseResult,
    page_title: str,
    wikitext: str,
    **extra,
) -> dict:
    """위키 세션이 없어 저장하지 못했을 때의 초안 결과입니다."""
    return {
        "page_title": page_title,
        "wikitext": wikitext,
        "url": _build_edit_url(parsed_url, page_title),
        "mock": False,
        "draft": True,
        "saved": False,
        "message": LOGIN_REQUIRED_MESSAGE,
        **extra,
    }


def _edit_summary(
    action: str,
    *,
    task_id: str,
    wiki_username: str | None,
    source_url: str | None = None,
) -> str:
    """위키 편집 요약문을 만듭니다 (예: "AI 자동 생성 [User] (task=..., model=...)")."""
    who = wiki_username or "?"
    source_part = f", source={source_url}" if source_url else ""
    return f"{action} [{who}] (task={task_id}{source_part}, model={settings.AI_MODEL})"


def _save_page(page, text: str, *, summary: str) -> None:
    """위키 페이지를 저장하고 권한 오류를 사용자 친화적 메시지로 변환합니다."""
    try:
        page.save(text, summary=summary)
    except mwclient.errors.ProtectedPageError as exc:
        raise PermissionError(
            f"위키에 '{page.name}' 문서를 저장할 권한이 없습니다. "
            "세션이 만료됐거나 편집 권한이 없는 계정일 수 있습니다. 다시 로그인해 보세요."
        ) from exc


def _require_existing_page(site: mwclient.Site, page_title: str):
    """문서가 존재하는지 확인하고 page 객체를 반환합니다. 없으면 PageConflictError."""
    page = site.pages[page_title]
    if not page.exists:
        raise PageConflictError(f"페이지 '{page_title}'가 존재하지 않습니다.")
    return page


# ─── 파일 업로드 ────────────────────────────────────────────────────────────

REPRESENTATIVE_IMAGE_PARAM_CANDIDATES = (
    "사진",
    "대표사진",
    "대표 사진",
    "image",
    "photo",
    "썸네일",
)

_MIME_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}


def find_representative_image_param(templatedata: dict | None) -> str:
    """TemplateData에서 대표 이미지 파라미터 이름을 찾는다."""
    params = (templatedata or {}).get("params") or {}
    for name in REPRESENTATIVE_IMAGE_PARAM_CANDIDATES:
        if name in params:
            return name
    for name in params:
        if "사진" in name or name.casefold() in {"image", "photo", "thumbnail"}:
            return name
    return "사진"


def _mw_safe_filename_part(text: str) -> str:
    """MediaWiki 업로드 API가 거부하지 않도록 파일명 조각을 정규화한다."""
    normalized = unicodedata.normalize("NFC", text or "")
    cleaned = "".join(
        ch for ch in normalized if unicodedata.category(ch)[0] != "C" or ch in ("\t", "\n", "\r")
    )
    safe = re.sub(r"[^\w.\-가-힣]+", "_", cleaned).strip("._ ")
    return safe or "image"


def sanitize_upload_filename(
    page_title: str,
    mime: str,
    original_filename: str | None = None,
    *,
    task_id: str | None = None,
) -> str:
    """위키 파일 업로드용 파일명을 만든다."""
    ext = _MIME_EXTENSIONS.get(mime, "jpg")
    if original_filename:
        base = _mw_safe_filename_part(original_filename.rsplit("/", 1)[-1])
        if "." in base:
            return base[:240]

    slug = _mw_safe_filename_part(page_title.strip())
    # 비ASCII 제목은 API normalization 경고를 피하기 위해 안전한 이름 사용
    if not slug.isascii() or not re.fullmatch(r"[\w.\-]+", slug):
        suffix = (task_id or "")[:8] or str(int(time.time()))
        slug = f"ai_doc_{suffix}"
    return f"{slug}.{ext}"[:240]


def _do_upload(site: mwclient.Site, content: bytes, filename: str, comment: str) -> None:
    """미디어위키에 단일 파일을 업로드한다."""
    site.upload(io.BytesIO(content), filename=filename, comment=comment, ignore=True)


def _api_error_detail(exc: mwclient.errors.APIError) -> str:
    """mwclient APIError에서 사람이 읽을 수 있는 사유를 뽑아낸다."""
    return exc.args[1] if len(exc.args) > 1 else str(exc)


def upload_representative_image(
    image: dict,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> str | None:
    """대표 이미지를 위키에 업로드하고 파일명을 반환한다. 실패 시 None."""
    mime = image.get("mime", "image/jpeg")
    filename = sanitize_upload_filename(page_title, mime, image.get("filename"), task_id=task_id)

    if settings.is_mediawiki_mock:
        return filename
    if not wiki_cookies:
        return None

    site, _ = _connect_site_with_cookies(wiki_cookies)
    comment = f"AI extension 대표 이미지 [{wiki_username or '?'}] (task={task_id})"
    try:
        _do_upload(site, base64.b64decode(image["base64"]), filename, comment)
        return filename
    except mwclient.errors.APIError as exc:
        raise PermissionError(f"대표 이미지 업로드 실패: {_api_error_detail(exc)}") from exc


def _gallery_filename(image: dict, page_title: str, index: int, task_id: str) -> str:
    """갤러리 이미지 한 장의 업로드 파일명을 만든다 (제목 + 순번 기준)."""
    return sanitize_upload_filename(
        f"{page_title} {index + 1}",
        image.get("mime", "image/jpeg"),
        image.get("filename"),
        task_id=task_id,
    )


def _deduplicate_filename(filename: str, taken: set[str], index: int) -> str:
    """이미 쓴 파일명이면 순번을 덧붙여 겹치지 않게 만든다."""
    if filename not in taken:
        return filename
    base, _, ext = filename.rpartition(".")
    return f"{base}_{index + 1}.{ext}" if ext else f"{filename}_{index + 1}"


def upload_gallery_images(
    images: list[dict],
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> list[str]:
    """추가 이미지 여러 장을 위키에 업로드하고 성공한 파일명 목록을 반환한다.

    개별 이미지 업로드 실패는 건너뛰고 나머지를 계속 진행한다(append 흐름을 막지 않음).
    """
    if not images:
        return []

    if settings.is_mediawiki_mock:
        return [_gallery_filename(img, page_title, i, task_id) for i, img in enumerate(images)]

    if not wiki_cookies:
        return []

    site, _ = _connect_site_with_cookies(wiki_cookies)
    comment = f"AI extension 추가 이미지 [{wiki_username or '?'}] (task={task_id})"
    uploaded: list[str] = []
    for index, image in enumerate(images):
        filename = _deduplicate_filename(
            _gallery_filename(image, page_title, index, task_id),
            set(uploaded),
            index,
        )
        try:
            _do_upload(site, base64.b64decode(image["base64"]), filename, comment)
            uploaded.append(filename)
        except mwclient.errors.APIError as exc:
            print(f"WARNING: 갤러리 이미지 업로드 실패 ({filename}): {_api_error_detail(exc)}")
    return uploaded


# ─── TemplateData 조회 ──────────────────────────────────────────────────────


def strip_template_namespace(title: str) -> str:
    """'틀:인물정보' → '인물정보'"""
    if ":" in title:
        return title.split(":", 1)[1]
    return title


def _localize(value) -> str:
    """TemplateData의 다국어 객체({en: '...', ko: '...'}) 또는 문자열을 단일 문자열로 정리."""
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


def _template_title(template_name: str) -> str:
    """TemplateData API에 넘길 'Template:이름' 형태의 제목을 만든다."""
    if template_name.startswith(("Template:", "틀:")):
        return template_name
    return f"Template:{template_name}"


def _normalize_templatedata_params(raw_params: dict) -> dict[str, dict]:
    """TemplateData 파라미터 정의를 내부에서 쓰는 평평한 형태로 정리한다."""
    return {
        name: {
            "label": _localize(param.get("label")),
            "description": _localize(param.get("description")),
            "required": bool(param.get("required")),
            "suggested": bool(param.get("suggested")),
            "type": param.get("type") or "unknown",
            "default": _localize(param.get("default")),
            "aliases": param.get("aliases", []),
        }
        for name, param in raw_params.items()
    }


def get_template_data(template_name: str) -> dict | None:
    """미디어위키 TemplateData API로 틀 파라미터 정의를 조회합니다."""
    if settings.is_mediawiki_mock:
        return None

    try:
        site, _ = _connect_site_readonly()
        result = site.api(
            "templatedata",
            titles=_template_title(template_name),
            redirects=1,
            includeMissingTitles=1,
        )
    except Exception as exc:
        print(f"WARNING: TemplateData 조회 실패 ({template_name}): {exc}")
        return None

    pages = result.get("pages")
    if not pages:
        return None

    page_data = next(iter(pages.values()))
    if page_data.get("missing"):
        return None

    raw_params = page_data.get("params") or {}
    if not raw_params:
        return None

    params = _normalize_templatedata_params(raw_params)
    return {
        "description": _localize(page_data.get("description")),
        "params": params,
        "param_order": page_data.get("paramOrder") or list(params.keys()),
    }


def list_mediawiki_template_names(limit: int = 500) -> list[str]:
    """미디어위키 틀 네임스페이스의 틀 이름 목록을 반환합니다."""
    if settings.is_mediawiki_mock:
        return []

    site, _ = _connect_site_readonly()
    names: list[str] = []
    apcontinue: str | None = None

    while len(names) < limit:
        params: dict = {
            "list": "allpages",
            "apnamespace": 10,
            "aplimit": min(500, limit - len(names)),
            "apfilterredir": "nonredirects",
        }
        if apcontinue:
            params["apcontinue"] = apcontinue

        result = site.get("query", **params)
        for page in result["query"].get("allpages", []):
            names.append(strip_template_namespace(page["title"]))

        apcontinue = result.get("continue", {}).get("apcontinue")
        if not apcontinue:
            break

    return sorted(set(names), key=lambda s: s.casefold())


# ─── 문서 목록·본문 조회 ────────────────────────────────────────────────────

# 문서 제목 조회 대상 네임스페이스: 본문(0), 틀(10), 분류(14), 사용자(2)
_BROWSE_NAMESPACES = (0, 10, 14)
_PREFIX_SEARCH_NAMESPACES = (0, 10, 14, 2)


def get_page_wikitext(page_title: str) -> str | None:
    """위키 문서의 현재 wikitext를 가져옵니다. 없으면 None."""
    if settings.is_mediawiki_mock:
        return None
    try:
        site, _ = _connect_site_readonly()
        page = site.pages[page_title]
        if not page.exists:
            return None
        return page.text()
    except Exception as exc:
        print(f"WARNING: 페이지 조회 실패 ({page_title}): {exc}")
        return None


def _append_unique(titles: list[str], candidates) -> None:
    """아직 없는 제목만 순서를 유지하며 목록에 덧붙인다."""
    for title in candidates:
        if title not in titles:
            titles.append(title)


def _search_titles(site: mwclient.Site, query: str, limit: int) -> list[str]:
    """전문 검색(list=search)으로 문서 제목을 찾는다."""
    result = site.get("query", list="search", srsearch=query, srlimit=limit)
    return [item["title"] for item in result["query"].get("search", [])]


def _allpages_titles(
    site: mwclient.Site,
    namespace: int,
    limit: int,
    prefix: str = "",
) -> list[str]:
    """한 네임스페이스의 문서 제목을 접두사 조건으로 나열한다."""
    params: dict = {"list": "allpages", "apnamespace": namespace, "aplimit": limit}
    if prefix:
        params["apprefix"] = prefix
    result = site.get("query", **params)
    return [page["title"] for page in result["query"].get("allpages", [])]


def list_page_titles(prefix: str = "", limit: int = 50) -> list[str]:
    """위키 문서 제목 목록 (모든 주요 네임스페이스)."""
    if settings.is_mediawiki_mock:
        return []

    try:
        site, _ = _connect_site_readonly()
        titles: list[str] = []

        if prefix:
            _append_unique(titles, _search_titles(site, prefix, limit))
            namespaces = _PREFIX_SEARCH_NAMESPACES
        else:
            namespaces = _BROWSE_NAMESPACES

        for namespace in namespaces:
            if len(titles) >= limit:
                break
            _append_unique(titles, _allpages_titles(site, namespace, limit, prefix=prefix))

        return titles[:limit]
    except Exception as exc:
        print(f"WARNING: 문서 목록 조회 실패: {exc}")
        return []


# ─── 문서 저장 ──────────────────────────────────────────────────────────────


def _resolve_title(site: mwclient.Site, base_title: str, wikitext: str) -> tuple[str, str]:
    """충돌 정책에 따라 최종 제목과 저장할 wikitext를 결정합니다."""
    policy = settings.PAGE_CONFLICT_POLICY
    page = site.pages[base_title]

    if not page.exists or policy == "overwrite":
        return base_title, wikitext

    if policy == "reject":
        raise PageConflictError(f"페이지 '{base_title}'가 이미 존재합니다.")

    if policy == "append":
        return base_title, f"{page.text()}\n\n{wikitext}"

    if policy == "suffix":
        counter = 2
        while site.pages[f"{base_title} ({counter})"].exists:
            counter += 1
        return f"{base_title} ({counter})", wikitext

    raise ValueError(f"알 수 없는 PAGE_CONFLICT_POLICY: {policy}")


def _save_new_page(
    wiki_cookies: dict,
    *,
    doc_title: str,
    wikitext: str,
    summary_action: str,
    task_id: str,
    wiki_username: str | None,
    source_url: str | None = None,
) -> dict:
    """충돌 정책을 적용해 새 문서를 사용자 세션으로 저장한다."""
    site, parsed_url = _connect_site_with_cookies(wiki_cookies)
    final_title, final_wikitext = _resolve_title(site, doc_title, wikitext)
    _save_page(
        site.pages[final_title],
        final_wikitext,
        summary=_edit_summary(
            summary_action,
            task_id=task_id,
            wiki_username=wiki_username,
            source_url=source_url,
        ),
    )
    return _saved_result(parsed_url, final_title, final_wikitext)


def upload_to_mediawiki(
    doc_title: str,
    template_name: str,
    fields: dict,
    body_wikitext: str | None,
    task_id: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> dict:
    """틀 필드로 wikitext를 생성해 미디어위키에 저장하거나 초안을 반환합니다."""
    wikitext = generate_wikitext(template_name, fields, body_wikitext)

    if settings.is_mediawiki_mock:
        time.sleep(1)
        return _mock_result(doc_title, wikitext)

    if wiki_cookies:
        return _save_new_page(
            wiki_cookies,
            doc_title=doc_title,
            wikitext=wikitext,
            summary_action="AI 자동 생성",
            task_id=task_id,
            wiki_username=wiki_username,
        )

    return _login_required_result(_wiki_parsed_url(), doc_title, wikitext)


def upload_wikitext_page(
    doc_title: str,
    wikitext: str,
    task_id: str,
    source_url: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> dict:
    """완성된 wikitext 페이지를 미디어위키에 저장하거나 편집 초안을 반환합니다."""
    if settings.is_mediawiki_mock:
        time.sleep(1)
        return _mock_result(doc_title, wikitext)

    if wiki_cookies:
        return _save_new_page(
            wiki_cookies,
            doc_title=doc_title,
            wikitext=wikitext,
            summary_action="디시 import",
            task_id=task_id,
            wiki_username=wiki_username,
            source_url=source_url,
        )

    return _login_required_result(
        _wiki_parsed_url(),
        doc_title,
        wikitext,
        source_url=source_url,
    )


def save_existing_page(
    page_title: str,
    new_wikitext: str,
    task_id: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> dict:
    """워커가 만든 수정본 wikitext를 기존 문서에 저장한다."""
    if settings.is_mediawiki_mock:
        return _mock_result(page_title, new_wikitext)

    if wiki_cookies:
        site, parsed_url = _connect_site_with_cookies(wiki_cookies)
        page = _require_existing_page(site, page_title)
        _save_page(
            page,
            new_wikitext,
            summary=_edit_summary("AI 문서 수정", task_id=task_id, wiki_username=wiki_username),
        )
        return _saved_result(parsed_url, page_title, new_wikitext)

    site, _ = _connect_site_readonly()
    _require_existing_page(site, page_title)
    return _login_required_result(_wiki_parsed_url(), page_title, new_wikitext)
