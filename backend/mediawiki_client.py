import time
from urllib.parse import quote, urlparse

import mwclient

from config import settings
from wikitext import generate_wikitext


class PageConflictError(Exception):
    pass


def _connect_site() -> tuple[mwclient.Site, urlparse]:
    parsed_url = urlparse(settings.MW_SITE_URL)
    host = parsed_url.netloc
    path = parsed_url.path if parsed_url.path.endswith("/") else parsed_url.path + "/"
    site = mwclient.Site(host, path=path, scheme=parsed_url.scheme)
    site.login(settings.MW_BOT_USERNAME, settings.MW_BOT_PASSWORD)
    return site, parsed_url


def _public_base_url(parsed_url) -> tuple[str, str, str]:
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
    scheme, host, path = _public_base_url(parsed_url)
    return f"{scheme}://{host}{path}index.php?title={quote(title.replace(' ', '_'))}"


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
    """미디어위키의 action=templatedata를 호출해 틀 파라미터 정의를 반환.
    TemplateData 확장이 없거나 파라미터가 정의되지 않은 경우 None.
    반환 형식: {"description": str, "params": {name: {label, description, required, type, aliases, suggested, default}}}.
    """
    if settings.is_mediawiki_mock:
        return None

    title = template_name if template_name.startswith("Template:") or template_name.startswith("틀:") else f"Template:{template_name}"

    try:
        site, _ = _connect_site()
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


def list_mediawiki_template_names(limit: int = 500) -> list[str]:
    if settings.is_mediawiki_mock:
        return []

    site, _ = _connect_site()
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
    task_id: str,
) -> dict:
    wikitext = generate_wikitext(template_name, fields)

    if settings.is_mediawiki_mock:
        time.sleep(1)
        return {
            "page_title": doc_title,
            "wikitext": wikitext,
            "url": f"http://mock-wiki-url.local/wiki/{quote(doc_title.replace(' ', '_'))}",
            "mock": True,
        }

    site, parsed_url = _connect_site()
    final_title, final_wikitext = _resolve_title(site, doc_title, wikitext)
    summary = f"AI 자동 생성 (task={task_id}, model={settings.AI_MODEL})"
    site.pages[final_title].save(final_wikitext, summary=summary)

    return {
        "page_title": final_title,
        "wikitext": final_wikitext,
        "url": _build_page_url(parsed_url, final_title),
        "mock": False,
    }


def upload_wikitext_page(
    doc_title: str,
    wikitext: str,
    task_id: str,
    source_url: str,
) -> dict:
    if settings.is_mediawiki_mock:
        time.sleep(1)
        return {
            "page_title": doc_title,
            "wikitext": wikitext,
            "url": f"http://mock-wiki-url.local/wiki/{quote(doc_title.replace(' ', '_'))}",
            "mock": True,
        }

    site, parsed_url = _connect_site()
    final_title, final_wikitext = _resolve_title(site, doc_title, wikitext)
    summary = (
        f"디시 import (task={task_id}, source={source_url}, model={settings.AI_MODEL})"
    )
    site.pages[final_title].save(final_wikitext, summary=summary)

    return {
        "page_title": final_title,
        "wikitext": final_wikitext,
        "url": _build_page_url(parsed_url, final_title),
        "mock": False,
    }
