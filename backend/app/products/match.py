"""기존 위키 문서와 제품 식별자를 대조한다. 문서를 수정하지 않는다.

점수 (상한 1):
- 모델번호/SKU가 제목이나 인포박스 SKU 필드와 같으면 0.96. 이 경우 exact.
- 정규화한 제품명이 제목 또는 인포박스 '이름'과 같으면 0.93. 이 경우 exact.
- 그 외에는 제조사 일치 0.15 + 제품명 토큰 포함률 0.85.
  포함률 0.85 이상이고 상대 문서의 SKU가 요청 SKU와 모순되지 않으면 exact.
- 0.55 이상이면 probable. 그 미만은 버린다.
"""

from __future__ import annotations

import re

from app.products.normalize import normalize_sku, query_recall

EXACT_TOKEN_RECALL = 0.85
PROBABLE_MIN = 0.55

_NAME_FIELDS = ("이름", "제품명")
_MAKER_FIELDS = ("제조사",)
_SKU_FIELDS = ("모델번호", "모델명", "모델", "SKU", "제품코드", "제품 코드", "제조사 제품 코드")
_FIELD_RE = re.compile(r"^\|\s*([^=|\n]+?)\s*=\s*(.*?)\s*$", re.MULTILINE)


def infobox_fields(wikitext: str) -> dict[str, str]:
    """첫 틀의 `|필드=값`만 모은다. 한 줄에 적힌 값만 본다."""
    fields: dict[str, str] = {}
    for match in _FIELD_RE.finditer(wikitext or ""):
        key = match.group(1).strip()
        value = match.group(2).strip()
        if key and value and key not in fields:
            fields[key] = value
    return fields


def _field(fields: dict[str, str], names: tuple[str, ...]) -> str:
    folded = {key.casefold(): value for key, value in fields.items()}
    for name in names:
        if value := folded.get(name.casefold()):
            return value
    return ""


def _sku_conflict(requested: str, candidate_sku: str) -> bool:
    if not requested or not candidate_sku:
        return False
    return requested != candidate_sku


def score_candidate(
    candidate: dict,
    *,
    product_name: str = "",
    manufacturer: str = "",
    model_number: str = "",
) -> dict | None:
    """후보 문서 하나의 점수. 기준 미달이면 None."""
    title = candidate.get("page_title") or ""
    fields = infobox_fields(candidate.get("wikitext") or "")
    page_name = _field(fields, _NAME_FIELDS) or title
    page_maker = _field(fields, _MAKER_FIELDS)
    page_sku = normalize_sku(_field(fields, _SKU_FIELDS))
    requested_sku = normalize_sku(model_number)
    matched_by: list[str] = []

    sku_hit = bool(requested_sku) and requested_sku in {page_sku, normalize_sku(title)}
    candidate_name = f"{title} {page_name}"
    recall = query_recall(product_name, candidate_name) if product_name else 0.0
    name_equal = recall == 1.0
    maker_hit = bool(manufacturer) and (
        manufacturer.casefold() in title.casefold()
        or manufacturer.casefold() in page_maker.casefold()
    )

    if sku_hit:
        confidence = 0.96
        matched_by.append("model_number")
        exact = True
    elif name_equal and not _sku_conflict(requested_sku, page_sku):
        confidence = 0.93
        matched_by.append("normalized_product_name")
        exact = True
    else:
        confidence = (0.15 if maker_hit else 0.0) + 0.85 * recall
        exact = (
            recall >= EXACT_TOKEN_RECALL
            and not _sku_conflict(requested_sku, page_sku)
            and bool(product_name)
        )
        if exact:
            confidence = max(confidence, 0.9)

    if maker_hit:
        matched_by.append("manufacturer")
    if product_name and recall > 0:
        matched_by.append("normalized_product_name")
    if not matched_by or confidence < PROBABLE_MIN:
        return None
    return {
        "page_title": title,
        "confidence": round(min(confidence, 1.0), 2),
        "matched_by": list(dict.fromkeys(matched_by)),
        "exact": exact,
    }


def match_products(candidates: list[dict], **query) -> dict:
    """exact 하나와 probable 목록. 점수가 같은 exact가 여럿이면 exact_match는 비운다."""
    scored = [
        item for item in (score_candidate(candidate, **query) for candidate in candidates) if item
    ]
    scored.sort(key=lambda item: item["confidence"], reverse=True)
    exacts = [item for item in scored if item["exact"]]
    exact = exacts[0] if len(exacts) == 1 else None
    probable = []
    for item in scored:
        if exact and item["page_title"] == exact["page_title"]:
            continue
        probable.append(
            {
                **{key: value for key, value in item.items() if key != "exact"},
                # probable은 사람이 확인하기 전까지 기존 문서를 고치는 근거로 쓰지 않는다
                "auto_edit_allowed": False,
            }
        )
    exact_payload = (
        None if exact is None else {key: value for key, value in exact.items() if key != "exact"}
    )
    return {"exact_match": exact_payload, "probable_matches": probable}
