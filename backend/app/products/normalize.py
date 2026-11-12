"""Normalize product names and SKUs for comparison. Treat case, spacing, hyphens, parentheses
and equivalent Korean/English brand spellings as the same tokens. Retain distinguishing
numbers such as capacity and chip generation.
"""

from __future__ import annotations

import re
import unicodedata

# Remove weak modifiers, but retain model numbers and capacities.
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
    """Return product name tokens in order, removing only modifiers."""
    return [token for token in _fold(text).split() if token not in _STOPWORDS]


def normalize_sku(value: str | None) -> str:
    """Keep uppercase alphanumerics in a SKU; ZT-D40820D-10P equals ZTD40820D10P."""
    return re.sub(r"[^0-9A-Za-z]", "", value or "").upper()


def query_recall(query: str, candidate: str) -> float:
    """Measure query token coverage; a short title does not equal a longer query."""
    query_tokens = set(name_tokens(query))
    candidate_tokens = set(name_tokens(candidate))
    if not query_tokens or not candidate_tokens:
        return 0.0
    return len(query_tokens & candidate_tokens) / len(query_tokens)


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
