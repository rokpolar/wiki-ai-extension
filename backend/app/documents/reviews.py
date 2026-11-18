"""Post a product review that the connected user supplied: their text, their photos and,
optionally, a link to where they read or wrote it. The AI formats; it never invents a review.

The page goes to `제품/후기/<username>`, numbered `<username> 2`, `<username> 3` like
Form:후기Form, and is saved under the user's own wiki account. It is created once and never
edited afterwards by the AI.

User text is accepted as the user's own, but it may not change who the page says wrote it:
the server builds the {{후기}} box, escapes everything it puts there, and parses the finished
page to confirm there is exactly that one box with exactly the fields it set.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import mwparserfromhell
from mwparserfromhell.nodes import Heading, Template

from app.core.titles import has_review_list, is_review_title, template_key
from app.images.files import ImageRejected, download_chatgpt_image
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
    create_review_page,
    get_page_snapshot,
    update_page,
)
from app.integrations.mediawiki.uploads import upload_gallery_reports
from app.products.projection import CONTRACT, public_product_document

SUMMARY = "ChatGPT 도움으로 사용자가 제공한 후기 등록"
CONNECT_SUMMARY = "후기 목록 연결 (ChatGPT 후기 등록)"
_MAX_NUMBER = 50
_REDIRECT = re.compile(r"^\s*#\s*(redirect|넘겨주기)", re.IGNORECASE)
_PRODUCT_TEMPLATES = frozenset(
    spec["template"].casefold() for spec in CONTRACT["categories"].values()
)
# Characters that would make a 사용 구성 value markup instead of text.
_PARAM_ESCAPES = str.maketrans(
    {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        "[": "&#91;",
        "]": "&#93;",
        "{": "&#123;",
        "}": "&#125;",
        "|": "&#124;",
        "~": "&#126;",
        "'": "&#39;",
        "_": "&#95;",
    }
)
# Tags whose content MediaWiki shows literally, so a "<!--" inside them opens nothing.
_LITERAL_TAGS = re.compile(
    r"<(nowiki|pre|syntaxhighlight|source|math)\b[^>]*(?<!/)>.*?</\1\s*>", re.DOTALL | re.IGNORECASE
)


class ReviewInputError(ValueError):
    """The request cannot become a review page; error_code names the cause."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code


def _today() -> str:
    return datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()


def _is_product(product: PageSnapshot) -> bool:
    """A product page has a product infobox and is not excluded by the shared policy."""
    if not public_product_document(product.page_title, product.wikitext):
        return False
    code = mwparserfromhell.parse(product.wikitext)
    return any(
        template_key(template.name) in _PRODUCT_TEMPLATES
        # Inside an HTML wrapper it still renders; inside another template's argument
        # (an {{#if:}} branch, an example) it may not.
        and not any(isinstance(node, Template) for node in code.get_ancestors(template))
        for template in code.filter_templates(recursive=True)
    )


def _product(product_title: str, wiki_cookies: dict) -> PageSnapshot:
    title = " ".join(str(product_title or "").replace("_", " ").split())
    if not title:
        raise ReviewInputError("product_required", "후기를 붙일 제품 문서 제목이 필요합니다.")
    product = get_page_snapshot(title, wiki_cookies=wiki_cookies)
    if not product.exists:
        raise ReviewInputError("product_missing", f"제품 문서 '{title}'가 없습니다.")
    if _REDIRECT.match(product.wikitext):
        raise ReviewInputError(
            "product_is_redirect", f"'{product.page_title}'는 넘겨주기입니다. 대상 문서를 쓰세요."
        )
    if product.namespace != 0 or is_review_title(product.page_title) or not _is_product(product):
        raise ReviewInputError("not_a_product", f"'{product.page_title}'는 제품 문서가 아닙니다.")
    return product


def _source(url: str) -> str:
    """The user's source link as a bare external URL that cannot carry markup."""
    url = str(url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc or re.search(r"[\s<>\[\]]", url):
        raise ReviewInputError("invalid_source_url", "출처는 공백 없는 http(s) 주소여야 합니다.")
    for char in "{}|'~\"":
        url = url.replace(char, quote(char))
    return url


def _param(value: str) -> str:
    return " ".join(str(value or "").split()).translate(_PARAM_ESCAPES)


def _template_name(template) -> str | None:
    """The name after the last colon of a transclusion, or None when it is computed.

    Taking the last segment covers every prefix MediaWiki accepts before a template name
    (subst:, 풀기:, 안전풀기:, msgnw:, 틀:, Template:) in any language without listing them.
    It also matches other pages that happen to end in :후기, which is fine for a refusal.
    """
    raw = re.sub(r"<!--.*?(-->|$)", "", str(template.name), flags=re.DOTALL).strip()
    if "{" in raw or "}" in raw:
        return None
    if raw.startswith("#"):
        return ""  # a parser function ({{#if:}}, {{#invoke:}}), not a page
    return template_key(raw.rsplit(":", 1)[-1])


def _body(review_text: str) -> str:
    text = str(review_text or "").strip()
    # MediaWiki hides everything after an unclosed comment; mwparserfromhell does not.
    if re.search(r"<!--(?:(?!-->).)*\Z", _LITERAL_TAGS.sub("", text), re.DOTALL):
        raise ReviewInputError("unclosed_comment", "본문에 닫히지 않은 <!-- 주석이 있습니다.")
    for template in mwparserfromhell.parse(text).filter_templates(recursive=True):
        name = _template_name(template)
        if name is None:
            raise ReviewInputError(
                "dynamic_template", "본문에 이름이 계산되는 틀 호출은 쓸 수 없습니다."
            )
        if name == "후기":
            raise ReviewInputError(
                "nested_review_box",
                "본문에 {{후기}} 틀을 넣지 마세요. 서버가 머리 상자를 만듭니다.",
            )
    return text


def _check_page(wikitext: str, expected: dict[str, str], headings: list[str]) -> None:
    """Parse the finished page: exactly one review box, first, with exactly our fields, and
    the photo and source sections still live (not swallowed by a comment or tag)."""
    code = mwparserfromhell.parse(wikitext)
    boxes = [t for t in code.filter_templates(recursive=True) if _template_name(t) == "후기"]
    first = code.filter_templates(recursive=False)[:1]
    if len(boxes) != 1 or first != boxes:
        raise ReviewInputError(
            "review_box_altered", "후기 머리 상자가 하나가 아니거나 바뀌었습니다."
        )
    fields = {str(p.name).strip(): str(p.value).strip() for p in boxes[0].params}
    if fields != expected:
        raise ReviewInputError("review_box_altered", "후기 머리 상자의 칸이 바뀌었습니다.")
    live = {str(node.title).strip() for node in code.nodes if isinstance(node, Heading)}
    if not set(headings) <= live:
        raise ReviewInputError(
            "section_hidden",
            "본문이 사진이나 출처 문단을 가립니다. 닫히지 않은 주석이나 태그를 확인하세요.",
        )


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
    fields = {"작성자": username, "작성일": date or _today()}
    if setup.strip():
        fields["사용 구성"] = _param(setup)
    if photos:
        fields["대표 사진"] = photos[0]
    parts = ["{{후기\n" + "".join(f"|{key}={value}\n" for key, value in fields.items()) + "}}"]
    body = _body(review_text)
    if body:
        parts.append(body)
    headings = []
    if photos[1:]:
        # The first photo is already in the box; only further photos need a gallery.
        lines = "\n".join(f"파일:{name}" for name in photos[1:])
        parts.append(f'== 사진 ==\n<gallery mode="packed" heights="200">\n{lines}\n</gallery>')
        headings.append("사진")
    if source_url:
        parts.append(f"== 출처 ==\n* {source_url}")
        headings.append("출처")
    wikitext = "\n\n".join(parts) + "\n"
    _check_page(wikitext, fields, headings)
    return wikitext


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


def _first_revision(title: str, wiki_cookies: dict) -> dict:
    """The first revision's user and edit summary; either may be hidden."""
    payload = WikiApi(cookies=wiki_cookies, timeout=15).get(
        action="query",
        prop="revisions",
        titles=title,
        rvprop="user|comment",
        rvdir="newer",
        rvlimit=1,
    )
    pages = payload.get("query", {}).get("pages", [])
    return ((pages[0] if pages else {}).get("revisions") or [{}])[0]


def _create(title: str, wikitext: str, product: PageSnapshot, session) -> PageSnapshot | dict:
    """Create the page, taking the next number when someone else holds the title.

    Each save carries a one-off marker in its edit summary. After an unconfirmed save the
    title is reread: the page is ours only if its first revision carries this marker.
    MediaWiki may have changed the text (signatures, for example), and the same account may
    have saved a different review there, so neither text nor author decides. A first revision
    whose summary cannot be read leaves the outcome unknown instead of saving again.
    """
    marker = f"[review {uuid.uuid4().hex[:12]}]"
    for _ in range(3):
        try:
            return create_review_page(
                title,
                wikitext,
                summary=f"{SUMMARY} {marker}",
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
        except WikiApiError as exc:
            if exc.code != "articleexists" and not exc.transient:
                raise
            if exc.code != "articleexists":
                unknown = {
                    "saved": "unknown",
                    "error_code": "save_outcome_unknown",
                    "page_title": title,
                    "message": "저장 결과를 확인하지 못했습니다. 이 제목을 먼저 확인하고, "
                    "없을 때만 다시 시도하세요.",
                }
                try:
                    current = get_page_snapshot(title, wiki_cookies=session.wiki_cookies)
                    first = _first_revision(title, session.wiki_cookies) if current.exists else {}
                except WikiApiError:
                    return unknown
                if not current.exists:
                    raise
                if "comment" not in first:
                    return unknown
                if marker in str(first["comment"]):
                    return current
            # Someone else holds this number; take the next one.
            title = _free_title(
                product.page_title,
                session.username,
                session.wiki_cookies,
                start=_number(title, session.username) + 1,
            )
    raise ReviewInputError("title_taken", "후기 문서 제목을 정하지 못했습니다. 다시 시도하세요.")


def _upload(images: list[dict], title: str, session) -> list[dict]:
    """Upload one photo at a time so a transport error on one keeps the others' results."""
    task_id = f"review-{uuid.uuid4().hex[:12]}"
    reports: list[dict] = []
    for image in images:
        try:
            reports += upload_gallery_reports(
                [image],
                page_title=title,
                task_id=task_id,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
        except Exception:  # noqa: BLE001 - one failed photo must not lose the uploaded ones
            reports.append({"status": "failed", "error_code": "upload_error", "filename": None})
    return reports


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
    preview = review_wikitext(
        username=session.username,
        review_text=review_text,
        setup=setup,
        photos=[f"사진 {index + 1}.jpg" for index in range(len(photos))],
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
    reports = _upload(images, title, session)
    uploaded = [item["filename"] for item in reports if item.get("filename")]
    if photos and not uploaded and not str(review_text or "").strip():
        return {"saved": False, "error_code": "photo_upload_failed", "photos": reports}

    # From here on every outcome reports the uploaded files, so they are never lost.
    try:
        wikitext = review_wikitext(
            username=session.username,
            review_text=review_text,
            setup=setup,
            photos=uploaded,
            source_url=source,
        )
        saved = _create(title, wikitext, product, session)
    except ReviewInputError as exc:
        return {
            "saved": False,
            "error_code": exc.error_code,
            "message": str(exc),
            "photos": reports,
        }
    except (WikiApiError, WikiPermissionError) as exc:
        return {
            "saved": False,
            "error_code": getattr(exc, "code", "") or "save_failed",
            "message": str(exc),
            "photos": reports,
        }
    if isinstance(saved, dict):
        return {**saved, "photos": reports}
    return {
        "saved": True,
        "page_title": saved.page_title,
        "revision_id": saved.revision_id,
        "url": saved.url,
        "photos": reports,
        "review_list": _connect(product, session),
    }
