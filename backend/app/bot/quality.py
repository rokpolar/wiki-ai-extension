"""봇 수집 대상·초안의 위키 등재 적합성 휴리스틱."""

from __future__ import annotations

import re
from typing import Any

from app.bot.products import normalize_product_title

JUNK_TITLE_KEYWORDS = (
    "중고",
    "데스크탑",
    "완제품",
    "리퍼",
    "복원",
    "번들",
    "패키지",
    "추천pc",
    "조립pc",
    "본체",
    "올인원",
    "노트북",
    "랩탑",
    "모니터",
    "키보드",
    "마우스",
)

MOTHERBOARD_SPEC_MARKERS = (
    "AMD(소켓",
    "인텔(소켓",
    "DDR4",
    "DDR5",
    "M-iTX",
    "M-ATX",
    "ATX",
    "E-ATX",
)

GPU_TITLE_HINTS = (
    "지포스",
    "라데온",
    "GEFORCE",
    "RTX ",
    "RX ",
    "GTX ",
    "ARC ",
    "QUADRO",
    "TITAN",
    "RADEON",
)

GPU_SPEC_MARKERS = (
    "GDDR",
    "CUDA",
    "스트림 프로세서",
    "메모리 용량",
    "PCIe",
    "D7 ",
    "D6 ",
    "RTX",
    "RX ",
)

MIN_SPECS_LEN = 15
MIN_DRAFT_COVERAGE_PCT = 10.0


def is_wiki_worthy_candidate(
    *,
    page_title: str,
    source_specs_text: str,
    template: str,
) -> tuple[bool, str]:
    """AI 호출 전: 다나와 목록 항목이 부품 단일 SKU인지 판별한다."""
    title = normalize_product_title(page_title)
    blob = f"{title} {source_specs_text or ''}".lower()

    if any(keyword in blob for keyword in JUNK_TITLE_KEYWORDS):
        return False, "junk_keyword"

    if len((source_specs_text or "").strip()) < MIN_SPECS_LEN:
        return False, "specs_too_short"

    if template == "Motherboard":
        if not any(marker in (source_specs_text or "") for marker in MOTHERBOARD_SPEC_MARKERS):
            return False, "weak_motherboard_specs"
        if not re.search(r"\b(B\d{3,4}|X\d{3,4}|Z\d{3,4}|A\d{3,4}|H\d{3,4})\b", title, re.I):
            if "소켓" not in (source_specs_text or ""):
                return False, "weak_motherboard_model"

    if template == "GPU":
        upper = title.upper()
        if not any(hint.upper() in upper or hint in title for hint in GPU_TITLE_HINTS):
            return False, "weak_gpu_title"
        if not any(marker in (source_specs_text or "") for marker in GPU_SPEC_MARKERS):
            if not re.search(r"\b(RTX|GTX|RX|ARC)\s*\d", title, re.I):
                return False, "weak_gpu_specs"

    return True, ""


def is_wiki_worthy_draft(
    *,
    fields: dict,
    body_wikitext: str,
    coverage: dict[str, Any],
    template: str,
) -> tuple[bool, str]:
    """AI 추출 후: 초안이 검토 큐에 올릴 최소 품질인지 판별한다."""
    cov_pct = float(coverage.get("coverage_pct") or 0)
    req_filled = int(coverage.get("required_filled") or 0)
    req_total = int(coverage.get("required_total") or 0)
    filled_fields = sum(1 for v in (fields or {}).values() if str(v).strip())
    has_body = bool((body_wikitext or "").strip())

    if req_total > 0 and req_filled == 0 and not has_body:
        return False, "no_required_fields"

    if cov_pct < MIN_DRAFT_COVERAGE_PCT and filled_fields < 2 and not has_body:
        return False, "low_coverage"

    if template in ("Motherboard", "GPU") and filled_fields == 0 and not has_body:
        return False, "empty_extraction"

    return True, ""
