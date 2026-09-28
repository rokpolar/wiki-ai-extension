"""다나와 통합검색·가격비교 목록 페이지 파서."""

from __future__ import annotations

import re
from typing import Any

BRAND_PREFIXES = (
    "MSI",
    "ASUS",
    "ASRock",
    "GIGABYTE",
    "Biostar",
    "EVGA",
    "NZXT",
    "PALIT",
    "ZOTAC",
    "COLORFUL",
    "GALAX",
    "갤럭시",
    "SAPPHIRE",
    "GAINWARD",
    "PowerColor",
    "XFX",
    "PNY",
    "Leadtek",
    "NVIDIA",
    "이엠텍",
    "INNO3D",
)

SPEC_MARKERS = (
    "AMD(소켓",
    "인텔(소켓",
    "DDR4",
    "DDR5",
    "M-iTX",
    "M-ATX",
    "ATX",
    "PCIe",
    "M.2",
    "GDDR",
    "CUDA",
    "스트림 프로세서",
    "메모리 용량",
    "지포스",
    "라데온",
    "RTX",
    "RX ",
)

_PRICE_RE = re.compile(r"^\d{1,3}(,\d{3})*원$")
_PCODE_RE = re.compile(r"https://prod\.danawa\.com/info/\?pcode=\d+(?:&cate=\d+)?")


class DanawaParseError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _looks_like_product_title(line: str) -> bool:
    text = line.strip()
    if len(text) < 8 or len(text) > 180:
        return False
    if any(
        x in text for x in ("검색 결과", "상품목록", "공유하기", "다나와", "로그인", "회원가입")
    ):
        return False
    if text.startswith("http"):
        return False
    upper = text.upper()
    return any(
        upper.startswith(prefix.upper() + " ") or f" {prefix.upper()} " in f" {upper} "
        for prefix in BRAND_PREFIXES
    )


def _is_price_line(line: str) -> bool:
    return bool(_PRICE_RE.match(line.strip()))


def _should_skip_between_title_and_spec(line: str) -> bool:
    text = line.strip()
    if not text:
        return True
    if text.startswith("[") and "]" in text:
        return True
    if "VS검색" in text or "선택된 상품" in text:
        return True
    return False


def _looks_like_spec_line(line: str) -> bool:
    text = line.strip()
    if len(text) < 20:
        return False
    if text.count("/") < 3 and text.count("_/_") < 2:
        return False
    return any(marker in text for marker in SPEC_MARKERS)


def _looks_like_spec_fragment(line: str) -> bool:
    text = line.strip()
    if not text or text == "/" or text == ":" or _is_price_line(text):
        return False
    if text in ("더보기", "UEFI"):
        return False
    if any(marker in text for marker in SPEC_MARKERS):
        return True
    if text.startswith(
        ("인텔 ", "AMD ", "VGA ", "USB ", "M.2", "무선랜", "블루투스", "SPS", "전원부")
    ):
        return True
    if re.match(r"^\d+(\.\d+)?Gbps$", text):
        return True
    return False


def _collect_specs(lines: list[str], title_idx: int) -> tuple[str, int]:
    """통합검색(한 줄 스펙)과 prod 목록(슬래시 분리) 형식을 모두 처리한다."""
    j = title_idx + 1
    if j < len(lines) and _looks_like_spec_line(lines[j]):
        return lines[j], j + 1

    parts: list[str] = []
    while j < len(lines) and j <= title_idx + 40:
        line = lines[j]
        if _looks_like_product_title(line) or _is_price_line(line):
            break
        if line == "/":
            j += 1
            continue
        if line == ":":
            j += 1
            continue
        if _should_skip_between_title_and_spec(line):
            j += 1
            continue
        if line == "더보기":
            break
        if parts and ("AMD(소켓" in line or "인텔(소켓" in line):
            break
        if line.startswith(":") and parts:
            parts[-1] = f"{parts[-1]} {line.lstrip(': ').strip()}"
            j += 1
            continue
        if _looks_like_spec_fragment(line):
            parts.append(line)
            j += 1
            continue
        if parts:
            break
        j += 1

    combined = " / ".join(parts).strip()
    if len(combined) >= 15 and any(marker in combined for marker in SPEC_MARKERS):
        return combined, j
    return "", max(title_idx + 1, j)


def _extract_product_url(lines: list[str], title_idx: int) -> str:
    """타이틀 인근 줄에서 다나와 상세 페이지(pcode) URL을 찾는다."""
    for offset in range(-3, 4):
        idx = title_idx + offset
        if 0 <= idx < len(lines):
            match = _PCODE_RE.search(lines[idx])
            if match:
                return match.group(0)
    return ""


def _matches_filter(title: str, specs: str, product_filter: dict[str, Any]) -> bool:
    blob = f"{title} {specs}".lower().replace("-", "")
    include = [k.lower().replace("-", "") for k in (product_filter.get("include_keywords") or [])]
    exclude = [k.lower() for k in (product_filter.get("exclude_keywords") or [])]
    if include and not all(keyword in blob for keyword in include):
        return False
    if any(keyword in blob for keyword in exclude):
        return False
    return True


def parse_danawa_search_text(
    text: str,
    *,
    product_filter: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """다나와 검색·목록 페이지 본문 텍스트에서 제품 후보를 추출한다."""
    product_filter = product_filter or {}
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    candidates: list[dict[str, str]] = []
    seen_titles: set[str] = set()

    i = 0
    while i < len(lines):
        line = lines[i]
        if not _looks_like_product_title(line):
            i += 1
            continue

        title = re.sub(r"\s+", " ", line).strip()
        specs_text, j = _collect_specs(lines, i)
        if specs_text and _matches_filter(title, specs_text, product_filter):
            norm = title.lower()
            if norm not in seen_titles:
                seen_titles.add(norm)
                candidates.append(
                    {
                        "source_title": title,
                        "page_title": title,
                        "source_specs_text": specs_text,
                        "source_product_url": _extract_product_url(lines, i),
                    }
                )
        i = max(i + 1, j)

    if not candidates:
        raise DanawaParseError(
            "DANAWA_EMPTY",
            "다나와 검색 결과에서 필터 조건에 맞는 제품 후보를 찾지 못했습니다.",
        )
    return candidates
