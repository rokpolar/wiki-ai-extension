"""제품명·SKU 표기를 비교 가능한 형태로 맞춘다.

대소문자, 공백, 하이픈, 괄호만 다르거나 '지포스'와 'GeForce'처럼
같은 말을 다른 문자로 쓴 경우를 같은 토큰으로 본다.
용량·칩 세대 숫자처럼 제품을 구분하는 토큰은 지우지 않는다.
"""

from __future__ import annotations

import re
import unicodedata

# 비교에 거의 도움이 안 되는 수식어. 모델 번호와 용량은 남긴다.
_STOPWORDS = frozenset({"gaming", "d6x", "the", "and"})
_SYNONYMS = (
    ("지포스", "geforce"),
    ("라데온", "radeon"),
)


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    for source, target in _SYNONYMS:
        folded = folded.replace(source, target)
    folded = folded.replace("_", " ")
    folded = re.sub(r"[()\[\]{}]", " ", folded)
    folded = re.sub(r"[-/]+", " ", folded)
    folded = re.sub(r"[^0-9a-z가-힣.+ ]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def name_tokens(text: str) -> list[str]:
    """비교용 제품명 토큰. 순서는 유지하고 수식어만 뺀다."""
    return [token for token in _fold(text).split() if token not in _STOPWORDS]


def normalize_sku(value: str | None) -> str:
    """SKU는 영숫자만 남겨 대문자로 맞춘다. ZT-D40820D-10P 와 ZTD40820D10P 가 같다."""
    return re.sub(r"[^0-9A-Za-z]", "", value or "").upper()


def query_recall(query: str, candidate: str) -> float:
    """질의 토큰이 후보에 들어 있는 비율. 짧은 문서 제목이 긴 질의와 같다고 보지 않는다."""
    query_tokens = set(name_tokens(query))
    candidate_tokens = set(name_tokens(candidate))
    if not query_tokens or not candidate_tokens:
        return 0.0
    return len(query_tokens & candidate_tokens) / len(query_tokens)


def name_similarity(left: str, right: str) -> float:
    """짧은 쪽 토큰이 긴 쪽에 얼마나 들어 있는지. 1이면 짧은 이름이 긴 이름에 포함된다.

    'RTX 4080 SUPER Trinity Black'처럼 용량을 생략한 표기가
    전체 상품명과 높게 맞도록, 양방향 Jaccard가 아니라 작은 집합의 포함률을 쓴다.
    """
    left_tokens = set(name_tokens(left))
    right_tokens = set(name_tokens(right))
    if not left_tokens or not right_tokens:
        return 0.0
    smaller, larger = (
        (left_tokens, right_tokens)
        if len(left_tokens) <= len(right_tokens)
        else (right_tokens, left_tokens)
    )
    return len(smaller & larger) / len(smaller)


def identity_key(text: str) -> str:
    """Full identity comparison retains every model/version token."""
    folded = re.sub(r"(?<!\d)\.|\.(?!\d)", "", _fold(text))
    return re.sub(r"[^0-9a-z가-힣.+]+", "", folded)


def canonical_product_id(category: str, manufacturer: str, model: str) -> str | None:
    """Same product id used when a document record is derived from infobox identity."""
    maker, name = identity_key(manufacturer), identity_key(model)
    if not category or not maker or not name:
        return None
    return f"{category}:{maker}:{name}"
