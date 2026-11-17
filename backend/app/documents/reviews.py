"""Post a product review that the connected user supplied: their text, their photos and,
optionally, a link to where they read or wrote it. The AI formats; it never invents a review.

The page goes to `제품/후기/<username>`, numbered `<username> 2`, `<username> 3` like
Form:후기Form, and is saved under the user's own wiki account. It is created once and never
edited afterwards by the AI.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from app.core.titles import has_review_list, is_review_title
from app.images.files import ImageRejected, download_chatgpt_image
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
    create_review_page,
    get_page_snapshot,
    update_page,
)
from app.integrations.mediawiki.uploads import upload_gallery_reports

SUMMARY = "ChatGPT 도움으로 사용자가 제공한 후기 등록"
CONNECT_SUMMARY = "후기 목록 연결 (ChatGPT 후기 등록)"
_MAX_NUMBER = 50
_REDIRECT = re.compile(r"^\s*#\s*(redirect|넘겨주기)", re.IGNORECASE)


class ReviewInputError(ValueError):
    """The request cannot become a review page; error_code names the cause."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code


def _today() -> str:
    return datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()


def _product(product_title: str, wiki_cookies: dict) -> PageSnapshot:
    title = " ".join(str(product_title or "").replace("_", " ").split())
    if not title:
        raise ReviewInputError("product_required", "후기를 붙일 제품 문서 제목이 필요합니다.")
    product = get_page_snapshot(title, wiki_cookies=wiki_cookies)
    if not product.exists:
        raise ReviewInputError("product_missing", f"제품 문서 '{title}'가 없습니다.")
    if product.namespace != 0 or is_review_title(product.page_title):
        raise ReviewInputError("not_a_product", f"'{product.page_title}'는 제품 문서가 아닙니다.")
    if _REDIRECT.match(product.wikitext):
        raise ReviewInputError(
            "product_is_redirect", f"'{product.page_title}'는 넘겨주기입니다. 대상 문서를 쓰세요."
        )
    return product


def _source(url: str) -> str:
    url = str(url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc or re.search(r"[\s\[\]<>]", url):
        raise ReviewInputError("invalid_source_url", "출처는 공백 없는 http(s) 주소여야 합니다.")
    return url


def _param(value: str) -> str:
    value = " ".join(str(value or "").split())
    if "{{" in value or "}}" in value:
        raise ReviewInputError("invalid_field", "사용 구성에는 틀 문법을 쓸 수 없습니다.")
    return value.replace("|", "{{!}}")


def _body(review_text: str) -> str:
    text = str(review_text or "").strip()
    if re.search(r"\{\{\s*(틀:|template:)?\s*후기\s*[|}]", text, re.IGNORECASE):
        raise ReviewInputError(
            "nested_review_box", "본문에 {{후기}} 틀을 넣지 마세요. 서버가 머리 상자를 만듭니다."
        )
    return text


def review_wikitext(
    *,
    username: str,
    review_text: str,
    setup: str = "",
    photos: list[str] | None = None,
    source_url: str = "",
    date: str | None = None,
) -> str:
    """The whole review page. 작성자 is always the connected account."""
    photos = [name for name in (photos or []) if name]
    head = ["{{후기", f"|작성자={username}", f"|작성일={date or _today()}"]
    if setup:
        head.append(f"|사용 구성={_param(setup)}")
    if photos:
        head.append(f"|대표 사진={photos[0]}")
    parts = ["\n".join(head) + "\n}}"]
    body = _body(review_text)
    if body:
        parts.append(body)
    if photos:
        lines = "\n".join(f"파일:{name}" for name in photos)
        parts.append(f'== 사진 ==\n<gallery mode="packed" heights="200">\n{lines}\n</gallery>')
    if source_url:
        parts.append(f"== 출처 ==\n* {source_url}")
    return "\n\n".join(parts) + "\n"


def _free_title(product_title: str, username: str, wiki_cookies: dict, start: int = 1) -> str:
    for number in range(start, _MAX_NUMBER + 1):
        suffix = "" if number == 1 else f" {number}"
        title = f"{product_title}/후기/{username}{suffix}"
        if not get_page_snapshot(title, wiki_cookies=wiki_cookies).exists:
            return title
    raise ReviewInputError("too_many_reviews", "이 제품에 같은 작성자의 후기가 너무 많습니다.")


def _number(title: str, username: str) -> int:
    tail = title.rsplit("/", 1)[-1][len(username) :].strip()
    return int(tail) if tail.isdigit() else 1


def _connect(product: PageSnapshot, session) -> dict:
    """Give the product page its review list once; a failure leaves the review in place."""
    if has_review_list(product.wikitext):
        return {"status": "already"}
    if product.revision_id is None:
        return {"status": "failed", "error": "제품 문서 revision을 읽지 못했습니다."}
    text = product.wikitext.rstrip("\n") + "\n\n== 후기 ==\n{{후기 목록}}\n"
    try:
        saved = update_page(
            product.page_title,
            text,
            base_revision_id=product.revision_id,
            summary=CONNECT_SUMMARY,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
    except (ValueError, WikiApiError, WikiPermissionError) as exc:
        return {"status": "failed", "error": str(exc)}
    return {"status": "added", "revision_id": saved.revision_id}


def submit_review(
    *,
    session,
    product_title: str,
    review_text: str = "",
    setup: str = "",
    photos: list[dict] | None = None,
    source_url: str = "",
    dry_run: bool = True,
) -> dict:
    """Preview (dry_run) or create one review page for the connected user."""
    photos = list(photos or [])
    if not str(review_text or "").strip() and not photos:
        raise ReviewInputError("empty_review", "후기 본문이나 사진 중 하나는 있어야 합니다.")
    product = _product(product_title, session.wiki_cookies)
    source = _source(source_url)
    title = _free_title(product.page_title, session.username, session.wiki_cookies)
    placeholders = [f"<사진 {index + 1}>" for index in range(len(photos))]
    preview = review_wikitext(
        username=session.username,
        review_text=review_text,
        setup=setup,
        photos=placeholders,
        source_url=source,
    )
    connect = "already" if has_review_list(product.wikitext) else "will_add"
    if dry_run:
        return {
            "saved": False,
            "dry_run": True,
            "page_title": title,
            "product_title": product.page_title,
            "wikitext": preview,
            "photo_count": len(photos),
            "review_list": connect,
        }

    images = []
    for index, photo in enumerate(photos):
        try:
            images.append(download_chatgpt_image(photo))
        except ImageRejected as exc:
            raise ReviewInputError(exc.error_code, f"사진 {index + 1}: {exc}") from exc
    reports = upload_gallery_reports(
        images,
        page_title=title,
        task_id=f"review-{uuid.uuid4().hex[:12]}",
        wiki_cookies=session.wiki_cookies,
        wiki_username=session.username,
    )
    uploaded = [item["filename"] for item in reports if item.get("filename")]
    if photos and not uploaded and not str(review_text or "").strip():
        return {"saved": False, "error_code": "photo_upload_failed", "photos": reports}

    wikitext = review_wikitext(
        username=session.username,
        review_text=review_text,
        setup=setup,
        photos=uploaded,
        source_url=source,
    )
    for _ in range(3):
        try:
            saved = create_review_page(
                title,
                wikitext,
                summary=SUMMARY,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
            break
        except WikiApiError as exc:
            if exc.code != "articleexists":
                raise
            # Someone took this number between the check and the save; take the next one.
            title = _free_title(
                product.page_title,
                session.username,
                session.wiki_cookies,
                start=_number(title, session.username) + 1,
            )
    else:
        raise ReviewInputError(
            "title_taken", "후기 문서 제목을 정하지 못했습니다. 다시 시도하세요."
        )
    return {
        "saved": True,
        "page_title": saved.page_title,
        "revision_id": saved.revision_id,
        "url": saved.url,
        "photos": reports,
        "review_list": _connect(product, session),
    }
