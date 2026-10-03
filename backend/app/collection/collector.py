"""갤러리 목록과 본문을 정해진 양만큼 읽어 원장에 쌓는다.

- 목록 파서는 일반 글 행만 읽는다 (공지·광고·사이드바 제외).
- 같은 글 번호는 한 번만 저장한다. 다음 실행은 저장한 커서 페이지부터 이어서 읽는다.
- 본문 hash가 바뀌면 수정된 글로 보고 후보를 다시 뽑는다.
- 삭제·차단·타임아웃은 상태로 남긴다. "언급 없음"으로 기록하지 않는다.
- 로그인·CAPTCHA·접근 제한은 우회하지 않는다. 차단을 받으면 그 실행을 멈춘다.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from app.collection.mentions import extract_mentions, is_build, is_sale
from app.core.config import settings
from app.integrations.dcinside.client import GALLERY_BASE_URL, DcClient
from app.integrations.dcinside.errors import DcFetchError, DcParseError
from app.integrations.dcinside.listing import parse_gallery_list
from app.integrations.dcinside.parser import parse_dc_post
from app.integrations.dcinside.url_validator import parse_dc_url
from app.plugin import store

_FAILURE_STATUS = {
    "BLOCKED": "blocked",
    "FETCH_TIMEOUT": "timeout",
    "FETCH_FAILED": "fetch_failed",
    "EMPTY": "fetch_failed",
}


def _posted(value: str | None) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y.%m.%d %H:%M:%S", "%Y-%m-%d", "%Y.%m.%d"):
        try:
            return datetime.strptime((value or "").strip(), fmt)
        except ValueError:
            continue
    return None


def _cursor(conn, gallery_id: str) -> dict:
    row = conn.execute(
        "SELECT * FROM collection_cursors WHERE gallery_id = ?", (gallery_id,)
    ).fetchone()
    return dict(row) if row else {"gallery_id": gallery_id, "next_page": 1}


def _save_cursor(conn, gallery_id: str, next_page: int) -> None:
    conn.execute(
        "INSERT INTO collection_cursors (gallery_id, next_page, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(gallery_id) DO UPDATE SET next_page = excluded.next_page, updated_at = excluded.updated_at",
        (gallery_id, next_page, time.time()),
    )


def _record_body(gallery_id: str, post, html: str, known: dict[str, str]) -> str:
    parsed = parse_dc_post(html, parse_dc_url(post.url))
    digest = hashlib.sha256(parsed.body_text.encode()).hexdigest()
    with store.connect() as conn:
        row = conn.execute(
            "SELECT body_hash FROM gallery_posts WHERE gallery_id = ? AND post_no = ?",
            (gallery_id, post.post_no),
        ).fetchone()
        changed = row is not None and row["body_hash"] not in (None, digest)
        conn.execute(
            "UPDATE gallery_posts SET body_hash = ?, status = 'fetched', error_code = NULL, fetched_at = ?, "
            "body_revisions = body_revisions + ? WHERE gallery_id = ? AND post_no = ?",
            (digest, time.time(), 1 if changed else 0, gallery_id, post.post_no),
        )
        if changed:
            conn.execute(
                "DELETE FROM product_mentions WHERE gallery_id = ? AND post_no = ?",
                (gallery_id, post.post_no),
            )
        sale, build = is_sale(post.title, post.subject), is_build(post.title, post.subject)
        for mention in extract_mentions(f"{post.title}\n{parsed.body_text}", known):
            conn.execute(
                "INSERT OR IGNORE INTO product_mentions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    gallery_id,
                    post.post_no,
                    mention.candidate_key,
                    mention.raw_text,
                    mention.match_kind,
                    int(build),
                    int(sale),
                ),
            )
    return "edited" if changed else "fetched"


def collect(
    client: DcClient,
    *,
    known: dict[str, str],
    gallery_id: str | None = None,
    now: datetime | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    gallery = gallery_id or settings.SFF_COLLECTION_GALLERY_ID
    cutoff = (now or datetime.now()) - timedelta(days=settings.SFF_COLLECTION_DAYS)
    summary = {"pages": 0, "new_posts": 0, "fetched": 0, "edited": 0, "failed": {}, "stopped": None}
    with store.connect() as conn:
        page = _cursor(conn, gallery)["next_page"]
    budget = settings.SFF_COLLECTION_MAX_POSTS_PER_RUN
    for _ in range(settings.SFF_COLLECTION_MAX_PAGES_PER_RUN):
        try:
            html = client.get_html(
                f"{GALLERY_BASE_URL}/mgallery/board/lists/", params={"id": gallery, "page": page}
            )
            posts = parse_gallery_list(html)
        except (DcFetchError, DcParseError) as exc:
            summary["stopped"] = f"list_{getattr(exc, 'code', 'error')}"
            break
        summary["pages"] += 1
        reached_cutoff = False
        for post in posts:
            posted = _posted(post.posted_at)
            if posted and posted < cutoff:
                reached_cutoff = True
                continue
            with store.connect() as conn:
                existing = conn.execute(
                    "SELECT status, fetched_at FROM gallery_posts WHERE gallery_id = ? AND post_no = ?",
                    (gallery, post.post_no),
                ).fetchone()
                if existing is None:
                    conn.execute(
                        "INSERT INTO gallery_posts (gallery_id, post_no, url, title, posted_at, subject, status) "
                        "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
                        (gallery, post.post_no, post.url, post.title, post.posted_at, post.subject),
                    )
                    summary["new_posts"] += 1
            revisit = settings.SFF_COLLECTION_REVISIT_DAYS * 86400
            if (
                existing
                and existing["status"] == "fetched"
                and time.time() - (existing["fetched_at"] or 0) < revisit
            ):
                continue
            if budget <= 0:
                summary["stopped"] = "post_budget"
                break
            budget -= 1
            sleep(settings.SFF_COLLECTION_REQUEST_DELAY_SEC)
            try:
                result = _record_body(gallery, post, client.get_html(post.url), known)
            except DcFetchError as exc:
                status = _FAILURE_STATUS.get(exc.code, "fetch_failed")
                if "404" in str(exc):
                    status = "deleted"
                with store.connect() as conn:
                    conn.execute(
                        "UPDATE gallery_posts SET status = ?, error_code = ? WHERE gallery_id = ? AND post_no = ?",
                        (status, exc.code, gallery, post.post_no),
                    )
                summary["failed"][status] = summary["failed"].get(status, 0) + 1
                if status == "blocked":
                    summary["stopped"] = "blocked"
                    break
                continue
            except DcParseError as exc:
                with store.connect() as conn:
                    conn.execute(
                        "UPDATE gallery_posts SET status = 'parse_failed', error_code = ? WHERE gallery_id = ? AND post_no = ?",
                        (exc.code, gallery, post.post_no),
                    )
                summary["failed"]["parse_failed"] = summary["failed"].get("parse_failed", 0) + 1
                continue
            summary[result] += 1
        if summary["stopped"]:
            break
        page = 1 if reached_cutoff else page + 1
        with store.connect() as conn:
            _save_cursor(conn, gallery, page)
        if reached_cutoff:
            summary["stopped"] = "reached_cutoff"
            break
    return summary


def mention_rows(gallery_id: str | None = None) -> list[dict]:
    gallery = gallery_id or settings.SFF_COLLECTION_GALLERY_ID
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM product_mentions WHERE gallery_id = ?", (gallery,)
        ).fetchall()
    return [dict(row) for row in rows]


def post_status_counts(gallery_id: str | None = None) -> dict:
    gallery = gallery_id or settings.SFF_COLLECTION_GALLERY_ID
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM gallery_posts WHERE gallery_id = ? GROUP BY status",
            (gallery,),
        ).fetchall()
    return {row["status"]: row["n"] for row in rows}
