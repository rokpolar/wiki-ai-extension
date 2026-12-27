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

import base64
import re
import uuid
from datetime import datetime
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import mwparserfromhell
from mwparserfromhell.nodes import Heading

from app.core.titles import has_review_list, is_review_title, template_key
from app.images.candidates import fetch_external_image, provenance_for_upload
from app.images.files import ImageRejected, download_chatgpt_image
from app.images.flow import PreparedImage, upload_batch
from app.images.prefetch import prefetch
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
    create_review_page,
    get_page_snapshot,
    update_page,
)
from app.integrations.mediawiki.uploads import UserSites, upload_gallery_reports
from app.products.projection import public_product_document
from app.sources.community import MAX_POST_IMAGES, fetch_post_images
from app.wikitext.patches import heading_key, insert_section, section_spans, trailing_block_start

SUMMARY = "ChatGPT 도움으로 사용자가 제공한 후기 등록"
CONNECT_SUMMARY = "후기 목록 연결 (ChatGPT 후기 등록)"
MAX_REVIEW_PHOTOS = MAX_POST_IMAGES
_MAX_NUMBER = 50
_REDIRECT = re.compile(r"^\s*#\s*(redirect|넘겨주기)", re.IGNORECASE)
_SCRIPT_EXT = re.compile(r"\.(?:php|aspx?|jsp|cgi|do)$", re.IGNORECASE)
_EXCLUDED_REVIEW_TARGETS = frozenset({"대문", "main page"})
_CHATGPT_FILE_HOSTS = ("oaiusercontent.com", "files.openai.com")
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


def _is_reviewable_target(product: PageSnapshot) -> bool:
    """Any public main-namespace article (product or general), excluding main/test/review pages."""
    if product.page_title.strip().casefold() in _EXCLUDED_REVIEW_TARGETS:
        return False
    return public_product_document(product.page_title, product.wikitext)


def _product(product_title: str, wiki_cookies: dict) -> PageSnapshot:
    title = " ".join(str(product_title or "").replace("_", " ").split())
    if not title:
        raise ReviewInputError("product_required", "후기를 붙일 문서 제목이 필요합니다.")
    product = get_page_snapshot(title, wiki_cookies=wiki_cookies)
    if not product.exists:
        raise ReviewInputError("product_missing", f"문서 '{title}'가 없습니다.")
    if _REDIRECT.match(product.wikitext):
        raise ReviewInputError(
            "product_is_redirect", f"'{product.page_title}'는 넘겨주기입니다. 대상 문서를 쓰세요."
        )
    if (
        product.namespace != 0
        or is_review_title(product.page_title)
        or not _is_reviewable_target(product)
    ):
        raise ReviewInputError(
            "not_a_product", f"'{product.page_title}'에는 후기를 연결할 수 없습니다."
        )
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


def _with_review_list(wikitext: str) -> str:
    """Add {{후기 목록}} once: in an existing 후기 section, or in a new one before the closing
    sections and trailing categories.
    """
    span = next(
        (s for s in section_spans(wikitext, 0) if heading_key(s["heading"]) == "후기"), None
    )
    if span is None:
        return insert_section(wikitext, 0, "후기", "{{후기 목록}}")
    body = wikitext[span["body_start"] : span["body_end"]]
    at = span["body_start"] + trailing_block_start(body)
    head, rest = wikitext[:at].rstrip("\n"), wikitext[at:].lstrip("\n")
    return f"{head}\n{{{{후기 목록}}}}\n" + (f"\n{rest}" if rest.strip() else "")


def _connect(product: PageSnapshot, session) -> dict:
    """Give the product page its review list once; a failure leaves the review in place."""
    if has_review_list(product.wikitext):
        return {"status": "already"}
    if product.revision_id is None:
        return {"status": "failed", "error": "제품 문서 revision을 읽지 못했습니다."}
    try:
        saved = update_page(
            product.page_title,
            _with_review_list(product.wikitext),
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
    sites = UserSites(session.wiki_cookies)
    reports: list[dict] = []
    for image in images:
        try:
            reports += upload_gallery_reports(
                [image],
                page_title=title,
                task_id=task_id,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
                sites=sites,
            )
        except Exception:  # noqa: BLE001 - one failed photo must not lose the uploaded ones
            reports.append({"status": "failed", "error_code": "upload_error", "filename": None})
    return reports


def _original_filename(image_url: str) -> str | None:
    name = (image_url or "").split("?", 1)[0].rsplit("/", 1)[-1].strip()
    if not name or _SCRIPT_EXT.search(name):
        return None
    return name


def _clean_photo_urls(photo_urls: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in photo_urls or []:
        url = str(raw or "").strip()
        if not url or url in seen:
            continue
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold()
        if any(host == d or host.endswith("." + d) for d in _CHATGPT_FILE_HOSTS):
            raise ReviewInputError(
                "use_photo_parameter",
                "ChatGPT 첨부 파일 주소입니다. photo_urls 대신 photos 파라미터를 쓰세요.",
            )
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
            or re.search(r"[\s<>\[\]]", url)
        ):
            raise ReviewInputError(
                "invalid_photo_url", "사진 주소는 공백 없는 공개 http(s) URL이어야 합니다."
            )
        seen.add(url)
        cleaned.append(url)
    return cleaned


def _prepare_external(image_url: str, source_url: str) -> PreparedImage | dict:
    """Download one post photo (with Referer); a dict is the reason it cannot be uploaded."""
    content, check = fetch_external_image(image_url, referer=source_url)
    if content is None:
        return {"status": "failed", "error_code": check.get("error_code") or "invalid_image"}
    provenance = provenance_for_upload(
        {
            "source_page_url": source_url or image_url,
            "image_url": image_url,
            "reuse_basis_type": "user_approved",
            "reuse_basis": "사용자가 제공한 후기 출처 게시글 이미지 (출처 표기)",
        }
    )
    return PreparedImage(
        payload={
            "base64": base64.b64encode(content).decode("ascii"),
            "mime": check["mime"],
            "width": check["width"],
            "height": check["height"],
            "filename": _original_filename(image_url),
        },
        report={"source": "external", "source_page_url": provenance["source_page_url"]},
        provenance=provenance,
    )


def _upload_external_urls(
    urls: list[str],
    title: str,
    source_url: str,
    session,
) -> list[dict]:
    """Download external post photos and upload each with File: provenance; one failed photo
    keeps the others' results.
    """
    outcomes = upload_batch(
        urls,
        lambda image_url: _prepare_external(image_url, source_url),
        page_title=title,
        task_id=f"review-{uuid.uuid4().hex[:12]}",
        wiki_cookies=session.wiki_cookies,
        wiki_username=session.username,
    )
    reports: list[dict] = []
    for image_url, outcome in zip(urls, outcomes, strict=True):
        result = {} if isinstance(outcome, Exception) else outcome
        uploaded = result.get("status") == "verified" and result.get("filename")
        reports.append(
            {
                "status": (result.get("upload_status") or "uploaded") if uploaded else "failed",
                "error_code": None if uploaded else result.get("error_code") or "upload_error",
                "filename": result["filename"] if uploaded else None,
                "image_url": image_url,
            }
        )
    return reports


def submit_review(
    *,
    session,
    product_title: str,
    review_text: str = "",
    setup: str = "",
    photos: list[dict] | None = None,
    photo_urls: list[str] | None = None,
    source_url: str = "",
    extract_source_photos: bool = False,
    dry_run: bool = True,
) -> dict:
    """Preview (dry_run) or create one review page for the connected user."""
    photos = list(photos or [])
    source = _source(source_url)
    external_urls = _clean_photo_urls(photo_urls)
    source_photo_warning = ""
    if extract_source_photos:
        if not source:
            raise ReviewInputError(
                "source_url_required",
                "extract_source_photos=true에는 원본 게시글 주소(source_url)가 필요합니다.",
            )
        extracted, err = fetch_post_images(source, max_images=MAX_REVIEW_PHOTOS)
        if err:
            source_photo_warning = str(err["message"])
        else:
            seen_urls = set(external_urls)
            for item in extracted:
                item_url = item["image_url"]
                if item_url not in seen_urls:
                    seen_urls.add(item_url)
                    external_urls.append(item_url)

    photos = photos[:MAX_REVIEW_PHOTOS]
    remaining_slots = max(0, MAX_REVIEW_PHOTOS - len(photos))
    external_urls = external_urls[:remaining_slots]
    total_photos = len(photos) + len(external_urls)

    if not str(review_text or "").strip() and total_photos == 0:
        if source_photo_warning:
            raise ReviewInputError(
                "source_photo_extract_failed",
                f"원본 게시글에서 사진을 추출하지 못했습니다: {source_photo_warning}",
            )
        raise ReviewInputError("empty_review", "후기 본문이나 사진 중 하나는 있어야 합니다.")
    product = _product(product_title, session.wiki_cookies)
    title = _free_title(product.page_title, session.username, session.wiki_cookies)
    preview = review_wikitext(
        username=session.username,
        review_text=review_text,
        setup=setup,
        photos=[f"사진 {index + 1}.jpg" for index in range(total_photos)],
        source_url=source,
    )
    connect = "already" if has_review_list(product.wikitext) else "will_add"
    if dry_run:
        out: dict = {
            "saved": False,
            "dry_run": True,
            "page_title": title,
            "product_title": product.page_title,
            "wikitext": preview,
            "photo_count": total_photos,
            "review_list": connect,
        }
        if external_urls:
            out["extracted_photo_urls"] = external_urls
        if source_photo_warning:
            out["source_photo_warning"] = source_photo_warning
        return out

    images: list[dict] = []
    for index, image in enumerate(prefetch(photos, download_chatgpt_image)):
        if isinstance(image, ImageRejected):
            raise ReviewInputError(image.error_code, f"사진 {index + 1}: {image}") from image
        if isinstance(image, Exception):
            raise image
        images.append(image)
    reports = _upload(images, title, session) if images else []
    if external_urls:
        reports += _upload_external_urls(external_urls, title, source, session)
    uploaded = list(dict.fromkeys(item["filename"] for item in reports if item.get("filename")))
    if total_photos and not uploaded and not str(review_text or "").strip():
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
    result: dict = {
        "saved": True,
        "page_title": saved.page_title,
        "revision_id": saved.revision_id,
        "url": saved.url,
        "photos": reports,
        "review_list": _connect(product, session),
    }
    if source_photo_warning:
        result["source_photo_warning"] = source_photo_warning
    return result
