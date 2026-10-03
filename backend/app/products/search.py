"""위키 검색으로 제품 후보 문서를 읽고 대조한다. 문서는 수정하지 않는다."""

from __future__ import annotations

from app.integrations.mediawiki.pages import get_page_wikitext, list_page_titles
from app.products.match import match_products

_CANDIDATE_LIMIT = 8


def find_product_pages(
    *,
    product_name: str = "",
    manufacturer: str = "",
    model_number: str = "",
) -> dict:
    """제목 검색과 후보 문서의 인포박스 필드를 함께 본다."""
    queries = [
        item.strip() for item in (model_number, product_name, manufacturer) if item and item.strip()
    ]
    titles: list[str] = []
    for query in queries:
        for title in list_page_titles(query, _CANDIDATE_LIMIT):
            if title not in titles:
                titles.append(title)
        if len(titles) >= _CANDIDATE_LIMIT:
            break
    candidates = []
    for title in titles[:_CANDIDATE_LIMIT]:
        candidates.append({"page_title": title, "wikitext": get_page_wikitext(title) or ""})
    return match_products(
        candidates,
        product_name=product_name,
        manufacturer=manufacturer,
        model_number=model_number,
    )
