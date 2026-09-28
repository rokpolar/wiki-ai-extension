"""다나와 상세 페이지 + 공식 스펙 URL 보강 (DDG fallback)."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError

from app.bot.discover import discover_urls
from app.core.config import settings
from app.integrations.url_fetcher import UrlFetchError, fetch_url_content


def _discover_urls_with_deadline(
    queries: list[str], trusted_domains: list[str], *, max_results: int, timeout_sec: float
) -> list[str]:
    """DDG 라이브러리가 rate-limit 상황에서 내부 재시도로 장시간 멈추는 것을 막기 위해
    전체 검색 호출에 벽시계 데드라인을 둔다. 데드라인을 넘기면 빈 목록을 반환한다
    (스레드 자체는 백그라운드에서 계속 종료를 기다리다 자연 소멸한다).
    """
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(discover_urls, queries, trusted_domains, max_results=max_results)
    try:
        return future.result(timeout=timeout_sec)
    except FutureTimeoutError:
        return []
    except Exception:
        return []
    finally:
        executor.shutdown(wait=False)


def enrich_from_danawa_detail(source_product_url: str, *, delay_sec: float | None = None) -> str:
    """다나와 상품 상세 페이지(스펙표 전체)를 직접 fetch한다.

    목록 페이지의 한 줄 요약 스펙보다 상세 페이지의 전체 스펙표가 더 풍부하므로,
    속도보다 데이터 품질을 우선해 매 호출 사이에 텀을 둔다.
    """
    if not source_product_url:
        return ""
    wait = settings.BOT_DANAWA_DETAIL_DELAY_SEC if delay_sec is None else delay_sec
    if wait > 0:
        time.sleep(wait)
    try:
        fetched = fetch_url_content(source_product_url)
    except UrlFetchError:
        return ""
    text = fetched.get("text") or ""
    return text[: settings.BOT_DANAWA_DETAIL_MAX_CHARS]


def enrich_product_specs(
    *,
    page_title: str,
    base_specs_text: str,
    trusted_domains: list[str],
    source_product_url: str = "",
    max_urls: int = 2,
) -> tuple[str, list[str]]:
    """다나와 목록/상세 스펙에 제조사 공식 페이지 텍스트를 보강한다."""
    chunks = [base_specs_text]

    detail_text = enrich_from_danawa_detail(source_product_url)
    if detail_text:
        chunks.append(f"[다나와 상세 스펙]\n{detail_text}")

    if not trusted_domains:
        return "\n\n".join(chunks), []

    queries = [f"{page_title} specifications", f"{page_title} specs"]
    urls = _discover_urls_with_deadline(
        queries, trusted_domains, max_results=max_urls + 2, timeout_sec=settings.BOT_DDG_TIMEOUT_SEC
    )
    if not urls:
        return "\n\n".join(chunks), []

    used_urls: list[str] = []
    for url in urls:
        if len(used_urls) >= max_urls:
            break
        if "danawa.com" in url:
            continue
        try:
            fetched = fetch_url_content(url)
        except UrlFetchError:
            continue
        used_urls.append(fetched["url"])
        chunks.append(f"[공식 스펙: {fetched['title']}]\n{fetched['text'][:4000]}")
    return "\n\n".join(chunks), used_urls
