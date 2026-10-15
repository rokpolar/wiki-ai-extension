"""문서 조회·저장.

저장 함수(publish_new_page / publish_page_edit)는 두 갈래로 끝난다.

1. 위키 세션 있음 → 사용자 권한으로 저장하고 saved 결과
2. 위키 세션 없음 → 저장하지 않고 편집 화면 링크가 담긴 draft 결과
"""

from __future__ import annotations

import logging

import mwclient
import mwclient.errors

from app.core.config import settings
from app.integrations.mediawiki.errors import PageConflictError, WikiPermissionError
from app.integrations.mediawiki.site import readonly_site, user_site
from app.integrations.mediawiki.urls import edit_url, page_url

logger = logging.getLogger(__name__)

LOGIN_REQUIRED_MESSAGE = "위키 로그인이 필요합니다. 편집 화면에서 검토 후 저장하세요."

# 문서 제목 조회 대상 네임스페이스: 본문(0), 틀(10), 분류(14), 사용자(2)
_BROWSE_NAMESPACES = (0, 10, 14)
_PREFIX_SEARCH_NAMESPACES = (0, 10, 14, 2)


# ─── 결과 모양 ─────────────────────────────────────────────────────────────


def _saved_result(page_title: str, wikitext: str) -> dict:
    return {
        "page_title": page_title,
        "wikitext": wikitext,
        "url": page_url(page_title),
        "draft": False,
        "saved": True,
    }


def _draft_result(page_title: str, wikitext: str, **extra) -> dict:
    return {
        "page_title": page_title,
        "wikitext": wikitext,
        "url": edit_url(page_title),
        "draft": True,
        "saved": False,
        "message": LOGIN_REQUIRED_MESSAGE,
        **extra,
    }


def edit_summary(
    action: str,
    *,
    task_id: str,
    wiki_username: str | None,
    source_url: str | None = None,
) -> str:
    """위키 편집 요약문 (예: "AI 자동 생성 [User] (task=..., model=...)")."""
    source_part = f", source={source_url}" if source_url else ""
    return f"{action} [{wiki_username or '?'}] (task={task_id}{source_part}, model={settings.AI_MODEL})"


# ─── 조회 ──────────────────────────────────────────────────────────────────


def get_page_wikitext(page_title: str) -> str | None:
    """문서의 현재 wikitext. 문서가 없으면 None."""
    page = readonly_site().pages[page_title]
    return page.text() if page.exists else None


def _append_unique(titles: list[str], candidates) -> None:
    for title in candidates:
        if title not in titles:
            titles.append(title)


def list_page_titles(prefix: str = "", limit: int = 50) -> list[str]:
    """문서 제목 검색 — 접두사가 있으면 전문 검색 결과를 먼저, 이어서 네임스페이스별 접두사 목록."""
    site = readonly_site()
    titles: list[str] = []
    if prefix:
        result = site.get("query", list="search", srsearch=prefix, srlimit=limit)
        _append_unique(titles, (item["title"] for item in result["query"].get("search", [])))

    for namespace in _PREFIX_SEARCH_NAMESPACES if prefix else _BROWSE_NAMESPACES:
        if len(titles) >= limit:
            break
        params: dict = {"list": "allpages", "apnamespace": namespace, "aplimit": limit}
        if prefix:
            params["apprefix"] = prefix
        result = site.get("query", **params)
        _append_unique(titles, (page["title"] for page in result["query"].get("allpages", [])))
    return titles[:limit]


# ─── 저장 ──────────────────────────────────────────────────────────────────


def resolve_title(site: mwclient.Site, base_title: str, wikitext: str) -> tuple[str, str]:
    """PAGE_CONFLICT_POLICY에 따라 최종 제목과 저장할 wikitext를 정한다."""
    policy = settings.PAGE_CONFLICT_POLICY
    page = site.pages[base_title]
    if not page.exists or policy == "overwrite":
        return base_title, wikitext
    if policy == "reject":
        raise PageConflictError(f"페이지 '{base_title}'가 이미 존재합니다.")
    if policy == "append":
        return base_title, f"{page.text()}\n\n{wikitext}"
    counter = 2
    while site.pages[f"{base_title} ({counter})"].exists:
        counter += 1
    return f"{base_title} ({counter})", wikitext


def _save(page, text: str, *, summary: str) -> None:
    try:
        page.save(text, summary=summary)
    except mwclient.errors.ProtectedPageError as exc:
        raise WikiPermissionError(
            f"위키에 '{page.name}' 문서를 저장할 권한이 없습니다. "
            "세션이 만료됐거나 편집 권한이 없는 계정일 수 있습니다. 다시 로그인해 보세요."
        ) from exc


def publish_new_page(
    doc_title: str,
    wikitext: str,
    *,
    summary_action: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
    source_url: str | None = None,
) -> dict:
    """새 문서를 사용자 권한으로 저장한다. 세션이 없으면 편집 링크가 담긴 초안을 반환한다."""
    extra = {"source_url": source_url} if source_url else {}
    if not wiki_cookies:
        return _draft_result(doc_title, wikitext, **extra)

    site = user_site(wiki_cookies)
    final_title, final_wikitext = resolve_title(site, doc_title, wikitext)
    _save(
        site.pages[final_title],
        final_wikitext,
        summary=edit_summary(
            summary_action, task_id=task_id, wiki_username=wiki_username, source_url=source_url
        ),
    )
    return {**_saved_result(final_title, final_wikitext), **extra}


def publish_page_edit(
    page_title: str,
    new_wikitext: str,
    *,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> dict:
    """기존 문서에 수정본을 저장한다. 문서가 없으면 PageConflictError."""
    site = user_site(wiki_cookies) if wiki_cookies else readonly_site()
    page = site.pages[page_title]
    if not page.exists:
        raise PageConflictError(f"페이지 '{page_title}'가 존재하지 않습니다.")
    if not wiki_cookies:
        return _draft_result(page_title, new_wikitext)

    _save(
        page,
        new_wikitext,
        summary=edit_summary("AI 문서 수정", task_id=task_id, wiki_username=wiki_username),
    )
    return _saved_result(page_title, new_wikitext)
