"""운영자가 수동으로 돌리는 수집 실행. ChatGPT 도구가 아니며 자동 스케줄은 기본으로 없다.

python -m app.collection.run
"""

from __future__ import annotations

import json

from app.collection.collector import collect, mention_rows, post_status_counts
from app.collection.mentions import score
from app.collection.queue import enqueue
from app.integrations.dcinside.client import DcClient
from app.integrations.mediawiki.pages import list_page_titles


def known_names() -> dict[str, str]:
    """위키 본문 문서 제목을 이미 아는 제품 이름으로 쓴다."""
    return {title: f"wiki:{title}" for title in list_page_titles("", 500)}


def enqueue_candidates(limit: int = 20) -> list[dict]:
    """점수 순 후보를 작업 큐에 넣는다. 모호한 후보는 unresolved로 넣는다."""
    out = []
    for row in score(mention_rows())[:limit]:
        state = "unresolved" if row["needs_review"] else "discovered"
        out.append(enqueue(row["candidate_key"], detail=row, state=state))
    return out


if __name__ == "__main__":
    summary = collect(DcClient(), known=known_names())
    print(
        json.dumps(
            {"summary": summary, "posts": post_status_counts()}, ensure_ascii=False, indent=2
        )
    )
