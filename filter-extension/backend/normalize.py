"""자유 텍스트 인포박스 값을 필터·정렬용으로 정규화한다.

인포박스 표준화(docs/infobox-standardization-plan.md)가 진행될수록
값이 깔끔해지고 이 레이어의 best-effort 파싱 정확도도 올라간다.
"""

from __future__ import annotations

import re

# 첫 수치 + (선택)단위. 예: "300mm", "11.2 L", "599,000원", "165 W", "16:10"
_NUM_RE = re.compile(
    r"(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)\s*([^\d\s,][^\d]*)?"
)
# 위키 링크/틀 잔재 제거: [[..|disp]] -> disp, {{..}} 제거
_WIKILINK_RE = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]+)\]\]")
_TEMPLATE_RE = re.compile(r"\{\{[^{}]*\}\}")
_HTML_RE = re.compile(r"<[^>]+>")
_DIM_SPLIT_RE = re.compile(r"\s*[x×*]\s*", re.IGNORECASE)


def clean_text(raw: str | None) -> str:
    """위키 마크업 잔재를 제거한 평문."""
    if not raw:
        return ""
    s = _TEMPLATE_RE.sub("", raw)
    s = _WIKILINK_RE.sub(r"\1", s)
    s = _HTML_RE.sub("", s)
    s = s.replace("'''", "").replace("''", "")
    return s.strip()


def parse_number(raw: str | None) -> tuple[float | None, str | None]:
    """첫 수치와 단위를 추출. ("300mm" -> (300.0, "mm"))."""
    text = clean_text(raw)
    if not text:
        return None, None
    m = _NUM_RE.search(text)
    if not m:
        return None, None
    num = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "").strip() or None
    return num, unit


def parse_dimensions(raw: str | None) -> list[float]:
    """'300 x 130 x 60' -> [300.0, 130.0, 60.0]."""
    text = clean_text(raw)
    if not text:
        return []
    parts = _DIM_SPLIT_RE.split(text)
    if len(parts) < 2:
        return []
    nums: list[float] = []
    for part in parts:
        n, _ = parse_number(part)
        if n is None:
            return []
        nums.append(n)
    return nums


def is_numeric_value(raw: str | None) -> bool:
    """값이 수치로 해석되는지."""
    n, _ = parse_number(raw)
    return n is not None


def numeric_ratio(values: list[str]) -> float:
    """값 목록 중 수치 해석 가능한 비율."""
    non_empty = [v for v in values if v and v.strip()]
    if not non_empty:
        return 0.0
    return sum(1 for v in non_empty if is_numeric_value(v)) / len(non_empty)


def distinct_values(values: list[str]) -> list[str]:
    """공백 제거 후 정렬된 distinct 평문 값."""
    seen: dict[str, None] = {}
    for v in values:
        c = clean_text(v)
        if c:
            seen.setdefault(c, None)
    return sorted(seen.keys(), key=str.casefold)
