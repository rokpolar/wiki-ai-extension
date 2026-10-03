"""게시글 본문에서 제품 후보를 뽑고, 수집한 것만으로 점수를 매긴다.

후보는 이미 아는 이름(위키 문서 제목, 제품 기록의 별칭)과 제조사 모델 번호 모양의 문자열만이다.
모호한 별칭은 후보로만 남기고 확정하지 않는다. 한 글 안에서 같은 제품을 여러 번 말해도 한 번으로 센다.
판매글은 점수에서 뺀다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.products.normalize import name_tokens, normalize_sku
from app.products.record import AMBIGUOUS_ALIASES

_MODEL_NUMBER = re.compile(r"\b[A-Z]{2,}[A-Z0-9]*-[A-Z0-9][A-Z0-9-]{2,}\b")
_SALE = re.compile(r"(판매|팝니다|ㅍㅁ|매입|삽니다|구매합니다|교환)")
_BUILD = re.compile(r"(완성|빌드|조립기|후기|세팅|입주)")


@dataclass(frozen=True)
class Mention:
    candidate_key: str
    raw_text: str
    match_kind: str  # known_title, alias, model_number, ambiguous_alias


def is_sale(title: str, subject: str | None) -> bool:
    return bool(_SALE.search(f"{subject or ''} {title}"))


def is_build(title: str, subject: str | None) -> bool:
    return bool(_BUILD.search(f"{subject or ''} {title}")) and not is_sale(title, subject)


def extract_mentions(text: str, known: dict[str, str]) -> list[Mention]:
    """known은 {표시 이름: candidate_key}. 위키 제목·별칭을 넣는다."""
    found: dict[str, Mention] = {}
    body_tokens = set(name_tokens(text))
    for name, key in known.items():
        tokens = set(name_tokens(name))
        if len(tokens) >= 2 and tokens <= body_tokens and key not in found:
            found[key] = Mention(key, name, "known_title")
    for alias in AMBIGUOUS_ALIASES:
        if alias in text:
            key = f"ambiguous:{alias}"
            found.setdefault(key, Mention(key, alias, "ambiguous_alias"))
    for match in _MODEL_NUMBER.findall(text.upper()):
        key = f"sku:{normalize_sku(match)}"
        found.setdefault(key, Mention(key, match, "model_number"))
    return list(found.values())


def score(rows: list[dict], wiki_gap: dict[str, float] | None = None) -> list[dict]:
    """rows: product_mentions 행. 실제로 수집한 글만 센다. 점수 구성 요소를 그대로 돌려준다."""
    by_key: dict[str, dict] = {}
    for row in rows:
        if row["is_sale"]:
            continue
        item = by_key.setdefault(
            row["candidate_key"],
            {
                "candidate_key": row["candidate_key"],
                "posts": set(),
                "build_posts": set(),
                "match_kind": row["match_kind"],
            },
        )
        item["posts"].add(row["post_no"])
        if row["is_build"]:
            item["build_posts"].add(row["post_no"])
    out = []
    for key, item in by_key.items():
        gap = (wiki_gap or {}).get(key, 1.0)
        posts = len(item["posts"])
        builds = len(item["build_posts"])
        out.append(
            {
                "candidate_key": key,
                "match_kind": item["match_kind"],
                "distinct_posts": posts,
                "build_posts": builds,
                "wiki_gap": gap,
                "score": round(posts + 2 * builds + 3 * gap, 2),
                "needs_review": item["match_kind"] == "ambiguous_alias",
            }
        )
    return sorted(out, key=lambda row: row["score"], reverse=True)
