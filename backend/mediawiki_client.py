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


def _build_page_url(parsed_url, title: str) -> str:
    host = parsed_url.netloc
    path = parsed_url.path if parsed_url.path.endswith("/") else parsed_url.path + "/"
    return f"{parsed_url.scheme}://{host}{path}index.php?title={quote(title.replace(' ', '_'))}"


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
