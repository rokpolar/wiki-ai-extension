import base64
import io
import re
import time
import unicodedata
from urllib.parse import quote, urlparse

import mwclient
import mwclient.errors
import requests

from auth import wiki_api_url
from config import settings
from wikitext import generate_wikitext


class PageConflictError(Exception):
    """페이지 제목 충돌 시 발생하는 예외."""

    pass


def _wiki_parsed_url() -> urlparse:
    """설정의 미디어위키 사이트 URL을 파싱해 반환합니다."""
    return urlparse(settings.MW_SITE_URL)


def _connect_site_readonly() -> tuple[mwclient.Site, urlparse]:
    """로그인 없이 읽기 전용 미디어위키 API에 연결합니다."""
    parsed_url = _wiki_parsed_url()
    host = parsed_url.netloc
    path = parsed_url.path if parsed_url.path.endswith("/") else parsed_url.path + "/"
    site = mwclient.Site(host, path=path, scheme=parsed_url.scheme)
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


def _connect_site_with_cookies(wiki_cookies: dict) -> tuple[mwclient.Site, urlparse]:
    """위키 세션 쿠키로 인증된 미디어위키 사이트에 연결합니다."""
    parsed_url = _wiki_parsed_url()
    host = parsed_url.netloc
    path = parsed_url.path if parsed_url.path.endswith("/") else parsed_url.path + "/"
    refreshed = _refresh_wiki_cookies(wiki_cookies)
    site = mwclient.Site(host, path=path, scheme=parsed_url.scheme, do_init=False)
    site.connection.cookies.update(refreshed)
    site.site_init()
    _assert_can_edit(site)
    return site, parsed_url


def _assert_can_edit(site: mwclient.Site) -> None:
    """로그인·편집 권한이 있는지 확인하고 없으면 PermissionError를 발생시킵니다."""
    if not site.logged_in:
        raise PermissionError("위키에 로그인되지 않았습니다. AI extension에서 다시 로그인하세요.")
    result = site.get("query", meta="userinfo", uiprop="rights")
    rights = result.get("query", {}).get("userinfo", {}).get("rights", [])
    if "edit" not in rights:
        raise PermissionError("위키 편집 권한이 없습니다. 편집 권한이 있는 계정으로 다시 로그인하세요.")


def _save_page(page, text: str, *, summary: str) -> None:
    """위키 페이지를 저장하고 권한 오류를 사용자 친화적 메시지로 변환합니다."""
    try:
        page.save(text, summary=summary)
    except mwclient.errors.ProtectedPageError as exc:
        raise PermissionError(
            f"위키에 '{page.name}' 문서를 저장할 권한이 없습니다. "
            "세션이 만료됐거나 편집 권한이 없는 계정일 수 있습니다. 다시 로그인해 보세요."
        ) from exc


def _public_base_url(parsed_url) -> tuple[str, str, str]:
    """공개 접근용 위키 URL의 scheme, host, path를 반환합니다."""
    if settings.MW_PUBLIC_URL:
        public = urlparse(settings.MW_PUBLIC_URL)
        host = public.netloc
        path = public.path if public.path.endswith("/") else public.path + "/"
        scheme = public.scheme or parsed_url.scheme
        return scheme, host, path
    host = parsed_url.netloc
    path = parsed_url.path if parsed_url.path.endswith("/") else parsed_url.path + "/"
    return parsed_url.scheme, host, path


def _build_page_url(parsed_url, title: str) -> str:
    """문서 제목으로 위키 문서 보기 URL을 만듭니다."""
    scheme, host, path = _public_base_url(parsed_url)
    return f"{scheme}://{host}{path}index.php?title={quote(title.replace(' ', '_'))}"


def _build_edit_url(parsed_url, title: str) -> str:
    """문서 제목으로 위키 편집 화면 URL을 만듭니다."""
    return f"{_build_page_url(parsed_url, title)}&action=edit"


REPRESENTATIVE_IMAGE_PARAM_CANDIDATES = ("사진", "대표사진", "대표 사진", "image", "photo", "썸네일")


def find_representative_image_param(templatedata: dict | None) -> str:
    """TemplateData에서 대표 이미지 파라미터 이름을 찾는다."""
    if templatedata and templatedata.get("params"):
        params = templatedata["params"]
        for name in REPRESENTATIVE_IMAGE_PARAM_CANDIDATES:
            if name in params:
                return name
        for name in params:
            lowered = name.casefold()
            if "사진" in name or lowered in {"image", "photo", "thumbnail"}:
                return name
    return "사진"


def _mime_extension(mime: str) -> str:
    return {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/gif": "gif",
        "image/webp": "webp",
    }.get(mime, "jpg")


def _mw_safe_filename_part(text: str) -> str:
    """MediaWiki 업로드 API가 거부하지 않도록 파일명 조각을 정규화한다."""
    normalized = unicodedata.normalize("NFC", text or "")
    cleaned = "".join(
        ch for ch in normalized
        if unicodedata.category(ch)[0] != "C" or ch in ("\t", "\n", "\r")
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
    ext = _mime_extension(mime)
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
    content = base64.b64decode(image["base64"])

    if settings.is_mediawiki_mock:
        return filename

    if not wiki_cookies:
        return None

    site, _ = _connect_site_with_cookies(wiki_cookies)
    who = wiki_username or "?"
    try:
        _do_upload(site, content, filename, f"AI extension 대표 이미지 [{who}] (task={task_id})")
        return filename
    except mwclient.errors.APIError as exc:
        detail = exc.args[1] if len(exc.args) > 1 else str(exc)
        raise PermissionError(f"대표 이미지 업로드 실패: {detail}") from exc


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
        return [
            sanitize_upload_filename(
                f"{page_title} {i + 1}", img.get("mime", "image/jpeg"), img.get("filename"), task_id=task_id
            )
            for i, img in enumerate(images)
        ]

    if not wiki_cookies:
        return []

    site, _ = _connect_site_with_cookies(wiki_cookies)
    who = wiki_username or "?"
    uploaded: list[str] = []
    seen: set[str] = set()
    for i, img in enumerate(images):
        mime = img.get("mime", "image/jpeg")
        filename = sanitize_upload_filename(
            f"{page_title} {i + 1}", mime, img.get("filename"), task_id=task_id
        )
        if filename in seen:
            base, _, ext = filename.rpartition(".")
            filename = f"{base}_{i + 1}.{ext}" if ext else f"{filename}_{i + 1}"
        try:
            _do_upload(
                site,
                base64.b64decode(img["base64"]),
                filename,
                f"AI extension 추가 이미지 [{who}] (task={task_id})",
            )
            uploaded.append(filename)
            seen.add(filename)
        except mwclient.errors.APIError as exc:
            detail = exc.args[1] if len(exc.args) > 1 else str(exc)
            print(f"WARNING: 갤러리 이미지 업로드 실패 ({filename}): {detail}")
    return uploaded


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


def get_template_data(template_name: str) -> dict | None:
    """미디어위키 TemplateData API로 틀 파라미터 정의를 조회합니다."""
    if settings.is_mediawiki_mock:
        return None

    title = template_name if template_name.startswith("Template:") or template_name.startswith("틀:") else f"Template:{template_name}"

    try:
        site, _ = _connect_site_readonly()
        result = site.api("templatedata", titles=title, redirects=1, includeMissingTitles=1)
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

    params: dict[str, dict] = {}
    for name, p in raw_params.items():
        params[name] = {
            "label": _localize(p.get("label")),
            "description": _localize(p.get("description")),
            "required": bool(p.get("required")),
            "suggested": bool(p.get("suggested")),
            "type": p.get("type") or "unknown",
            "default": _localize(p.get("default")),
            "aliases": p.get("aliases", []),
        }

    param_order = page_data.get("paramOrder") or list(params.keys())

    return {
        "description": _localize(page_data.get("description")),
        "params": params,
        "param_order": param_order,
    }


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


def list_page_titles(prefix: str = "", limit: int = 50) -> list[str]:
    """위키 문서 제목 목록 (모든 주요 네임스페이스)."""
    if settings.is_mediawiki_mock:
        return []
    try:
        site, _ = _connect_site_readonly()
        titles: list[str] = []
        if prefix:
            search_result = site.get(
                "query",
                list="search",
                srsearch=prefix,
                srlimit=limit,
            )
            for item in search_result["query"].get("search", []):
                title = item["title"]
                if title not in titles:
                    titles.append(title)

            if len(titles) < limit:
                for ns in (0, 10, 14, 2):
                    prefix_result = site.get(
                        "query",
                        list="allpages",
                        apnamespace=ns,
                        aplimit=limit,
                        apprefix=prefix,
                    )
                    for page in prefix_result["query"].get("allpages", []):
                        title = page["title"]
                        if title not in titles:
                            titles.append(title)
                    if len(titles) >= limit:
                        break
            titles = titles[:limit]
        else:
            for ns in (0, 10, 14):
                result = site.get("query", list="allpages", apnamespace=ns, aplimit=limit)
                for page in result["query"].get("allpages", []):
                    title = page["title"]
                    if title not in titles:
                        titles.append(title)
                    if len(titles) >= limit:
                        break
                if len(titles) >= limit:
                    break
            titles = titles[:limit]
        return titles
    except Exception as exc:
        print(f"WARNING: 문서 목록 조회 실패: {exc}")
        return []


def append_to_page(
    page_title: str,
    append_wikitext: str,
    task_id: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> dict:
    """기존 문서에 내용을 추가합니다."""
    if settings.is_mediawiki_mock:
        return {
            "page_title": page_title,
            "wikitext": append_wikitext,
            "url": f"http://mock-wiki-url.local/wiki/{quote(page_title.replace(' ', '_'))}",
            "mock": True,
            "draft": True,
            "saved": False,
        }

    # 사용자 세션으로 저장 (인증된 사용자)
    if wiki_cookies:
        site, parsed_url = _connect_site_with_cookies(wiki_cookies)
        page = site.pages[page_title]
        if not page.exists:
            raise PageConflictError(f"페이지 '{page_title}'가 존재하지 않습니다.")
        existing = page.text()
        combined = f"{existing}\n\n{append_wikitext}"
        who = wiki_username or "?"
        summary = f"AI 문서 수정 [{who}] (task={task_id}, model={settings.AI_MODEL})"
        _save_page(page, combined, summary=summary)
        return {
            "page_title": page_title,
            "wikitext": combined,
            "url": _build_page_url(parsed_url, page_title),
            "mock": False,
            "draft": False,
            "saved": True,
        }

    parsed_url = _wiki_parsed_url()
    site, _ = _connect_site_readonly()
    page = site.pages[page_title]
    if not page.exists:
        raise PageConflictError(f"페이지 '{page_title}'가 존재하지 않습니다.")
    existing = page.text()
    combined = f"{existing}\n\n{append_wikitext}"
    return {
        "page_title": page_title,
        "wikitext": combined,
        "url": _build_edit_url(parsed_url, page_title),
        "mock": False,
        "draft": True,
        "saved": False,
        "message": "위키 로그인이 필요합니다. 편집 화면에서 검토 후 저장하세요.",
    }


def save_existing_page(
    page_title: str,
    new_wikitext: str,
    task_id: str,
    wiki_cookies: dict | None = None,
    wiki_username: str | None = None,
) -> dict:
    """워커가 만든 수정본 wikitext를 기존 문서에 저장한다."""
    if settings.is_mediawiki_mock:
        return {
            "page_title": page_title,
            "wikitext": new_wikitext,
            "url": f"http://mock-wiki-url.local/wiki/{quote(page_title.replace(' ', '_'))}",
            "mock": True,
            "draft": True,
            "saved": False,
        }

    # 사용자 세션으로 저장 (인증된 사용자)
    if wiki_cookies:
        site, parsed_url = _connect_site_with_cookies(wiki_cookies)
        page = site.pages[page_title]
        if not page.exists:
            raise PageConflictError(f"페이지 '{page_title}'가 존재하지 않습니다.")
        who = wiki_username or "?"
        summary = f"AI 문서 수정 [{who}] (task={task_id}, model={settings.AI_MODEL})"
        _save_page(page, new_wikitext, summary=summary)
        return {
            "page_title": page_title,
            "wikitext": new_wikitext,
            "url": _build_page_url(parsed_url, page_title),
            "mock": False,
            "draft": False,
            "saved": True,
        }

    parsed_url = _wiki_parsed_url()
    site, _ = _connect_site_readonly()
    if not site.pages[page_title].exists:
        raise PageConflictError(f"페이지 '{page_title}'가 존재하지 않습니다.")
    return {
        "page_title": page_title,
        "wikitext": new_wikitext,
        "url": _build_edit_url(parsed_url, page_title),
        "mock": False,
        "draft": True,
        "saved": False,
        "message": "위키 로그인이 필요합니다. 편집 화면에서 검토 후 저장하세요.",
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
        query = result["query"]
        for page in query.get("allpages", []):
            names.append(strip_template_namespace(page["title"]))

        apcontinue = result.get("continue", {}).get("apcontinue")
        if not apcontinue:
            break

    return sorted(set(names), key=lambda s: s.casefold())


def _resolve_title(site: mwclient.Site, base_title: str, wikitext: str) -> tuple[str, str]:
    """충돌 정책에 따라 최종 제목과 저장할 wikitext를 결정합니다."""
    policy = settings.PAGE_CONFLICT_POLICY
    page = site.pages[base_title]

    if not page.exists:
        return base_title, wikitext

    if policy == "overwrite":
        return base_title, wikitext

    if policy == "reject":
        raise PageConflictError(f"페이지 '{base_title}'가 이미 존재합니다.")

    if policy == "append":
        existing = page.text()
        combined = f"{existing}\n\n{wikitext}"
        return base_title, combined

    if policy == "suffix":
        counter = 2
        while True:
            candidate = f"{base_title} ({counter})"
            if not site.pages[candidate].exists:
                return candidate, wikitext
            counter += 1

    raise ValueError(f"알 수 없는 PAGE_CONFLICT_POLICY: {policy}")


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
        return {
            "page_title": doc_title,
            "wikitext": wikitext,
            "url": f"http://mock-wiki-url.local/wiki/{quote(doc_title.replace(' ', '_'))}",
            "mock": True,
            "draft": True,
            "saved": False,
        }

    # 사용자 세션으로 저장 (인증된 사용자)
    if wiki_cookies:
        site, parsed_url = _connect_site_with_cookies(wiki_cookies)
        final_title, final_wikitext = _resolve_title(site, doc_title, wikitext)
        who = wiki_username or "?"
        summary = f"AI 자동 생성 [{who}] (task={task_id}, model={settings.AI_MODEL})"
        _save_page(site.pages[final_title], final_wikitext, summary=summary)
        return {
            "page_title": final_title,
            "wikitext": final_wikitext,
            "url": _build_page_url(parsed_url, final_title),
            "mock": False,
            "draft": False,
            "saved": True,
        }

    parsed_url = _wiki_parsed_url()
    return {
        "page_title": doc_title,
        "wikitext": wikitext,
        "url": _build_edit_url(parsed_url, doc_title),
        "mock": False,
        "draft": True,
        "saved": False,
        "message": "위키 로그인이 필요합니다. 편집 화면에서 검토 후 저장하세요.",
    }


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
        return {
            "page_title": doc_title,
            "wikitext": wikitext,
            "url": f"http://mock-wiki-url.local/wiki/{quote(doc_title.replace(' ', '_'))}",
            "mock": True,
            "draft": True,
            "saved": False,
        }

    # 사용자 세션으로 저장 (인증된 사용자)
    if wiki_cookies:
        site, parsed_url = _connect_site_with_cookies(wiki_cookies)
        final_title, final_wikitext = _resolve_title(site, doc_title, wikitext)
        who = wiki_username or "?"
        summary = f"디시 import [{who}] (task={task_id}, source={source_url}, model={settings.AI_MODEL})"
        _save_page(site.pages[final_title], final_wikitext, summary=summary)
        return {
            "page_title": final_title,
            "wikitext": final_wikitext,
            "url": _build_page_url(parsed_url, final_title),
            "mock": False,
            "draft": False,
            "saved": True,
        }

    parsed_url = _wiki_parsed_url()
    return {
        "page_title": doc_title,
        "wikitext": wikitext,
        "url": _build_edit_url(parsed_url, doc_title),
        "mock": False,
        "draft": True,
        "saved": False,
        "source_url": source_url,
        "message": "위키 로그인이 필요합니다. 편집 화면에서 검토 후 저장하세요.",
    }
