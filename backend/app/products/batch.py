"""여러 제품 URL을 한 번에 추출한다. 생성은 하지 않는다.

한 항목의 실패가 나머지를 멈추지 않는다. 상한을 넘는 요청은 추출을 시작하지 않고 거절한다.
"""

from __future__ import annotations

from collections.abc import Callable

from app.products.template_map import map_product_to_template
from app.sources.product import fetch_product_source

BULK_EXTRACT_MAX_ITEMS = 20


def bulk_extract_products(
    items: list[dict],
    *,
    template_name: str = "",
    fetch_one: Callable[[str], dict] = fetch_product_source,
) -> dict:
    if not items:
        raise ValueError("items가 비어 있습니다.")
    if len(items) > BULK_EXTRACT_MAX_ITEMS:
        raise ValueError(f"한 번에 {BULK_EXTRACT_MAX_ITEMS}개까지 추출할 수 있습니다.")

    success: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []
    warnings: list[str] = []
    seen: set[str] = set()

    for index, item in enumerate(items):
        url = str((item or {}).get("url") or "").strip()
        if not url:
            skipped.append({"index": index, "url": "", "reason": "url이 비어 있습니다."})
            continue
        if url in seen:
            skipped.append(
                {"index": index, "url": url, "reason": "같은 요청 안에서 URL이 중복입니다."}
            )
            continue
        seen.add(url)
        try:
            product = fetch_one(url)
        except Exception as exc:  # 한 URL의 버그가 배치를 중단시키지 않는다.
            failed.append(
                {"index": index, "url": url, "error_type": "unknown", "message": str(exc)}
            )
            continue
        if not product.get("success", False):
            failed.append(
                {
                    "index": index,
                    "url": url,
                    "error_type": product.get("error_type") or "unknown",
                    "message": product.get("message") or "추출에 실패했습니다.",
                }
            )
            continue
        mapped = map_product_to_template(product, template_name) if template_name else None
        success.append({"index": index, "url": url, "product": product, "template": mapped})
        warnings.extend(f"{url}: {warning}" for warning in product.get("warnings") or [])

    return {
        "processed": len(items),
        "success": success,
        "skipped": skipped,
        "failed": failed,
        "warnings": warnings,
    }
