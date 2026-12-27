"""Find photo candidates on pages the model already opened, and upload one image to the wiki.

`find_page_images` reads at most five pages in parallel under one overall time limit and
returns whatever finished, so a slow site never times out the ChatGPT call. Every candidate
it returns has passed the same byte check an upload does. `upload_wiki_image` only uploads:
the page is changed afterwards through `save_wiki_page(photo_filename=...)`.
"""

from __future__ import annotations

import base64
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any
from urllib.parse import urlsplit

from app.documents.compact import canonical_image_key
from app.images.acquisition import default_html_fetcher
from app.images.candidates import fetch_external_image, provenance_for_upload, source_domain
from app.images.extract import extract_image_candidates
from app.images.files import ImageRejected, download_chatgpt_image
from app.images.flow import PreparedImage, upload_and_verify, upload_batch
from app.images.sources import ADAPTERS
from app.sources.community import (
    MAX_POST_IMAGES,
    extract_post_images,
    fetch_post_images,
    is_dcinside_url,
)
from app.sources.errors import BLOCK_STATUSES, challenge_failure
from app.sources.fallbacks import blocked_source_fallback

UPLOAD_TASK_ID = "chatgpt-plugin"
MAX_URLS = 5
MAX_CANDIDATES = MAX_POST_IMAGES
MAX_BATCH_UPLOAD = MAX_POST_IMAGES
TOTAL_TIMEOUT_SEC = 20.0
# Page reads may use most of the budget; image byte checks get what remains.
PAGE_PHASE_SEC = 12.0
_WORKERS = 6
_CHATGPT_FILE_HOSTS = ("oaiusercontent.com", "files.openai.com")
_COMMONS_HOSTS = ("wikimedia.org", "wikipedia.org")
_PRESS_HOST = re.compile(r"^(?:press|media|newsroom|news|pr)\.", re.I)
_PRESS_PATH = re.compile(r"/(?:press|newsroom|media-?kit|presskit|pressroom)(?:/|$)", re.I)
_TOKEN = re.compile(r"[a-z0-9]+")
_CHALLENGE_REASON = "remote_block"
_BLOCK_REASONS = frozenset({_CHALLENGE_REASON, *(f"http_{status}" for status in BLOCK_STATUSES)})
_SCRIPT_EXT = re.compile(r"\.(?:php|aspx?|jsp|cgi|do)$", re.I)
_THIRD_PARTY_NOTE = (
    "리뷰/쇼핑몰 등 제3자 사이트 이미지입니다. 공식/Commons 이미지가 없을 때 쓰고, "
    "업로드하면 출처가 File: 문서에 기록됩니다."
)


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return ""


def _host_matches(host: str, domains) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def source_type(image_url: str, page_url: str, product_name: str = "") -> str:
    """official_or_commons for Wikimedia, manufacturer, press and known gallery sites;
    review_or_third_party for everything else.
    """
    hosts = {_host(image_url), _host(page_url)} - {""}
    if any(_host_matches(host, _COMMONS_HOSTS) for host in hosts):
        return "official_or_commons"
    page_host = _host(page_url)
    if any(adapter.supports(page_url) for adapter in ADAPTERS):
        return "official_or_commons"
    if _PRESS_HOST.match(page_host) or _PRESS_PATH.search(urlsplit(page_url).path or ""):
        return "official_or_commons"
    labels = page_host.split(".")
    domain = labels[-2] if len(labels) >= 2 else page_host
    words = [w for w in _TOKEN.findall(product_name.casefold()) if len(w) >= 3]
    if words and domain and (domain.startswith(words[0]) or words[0].startswith(domain)):
        return "official_or_commons"
    return "review_or_third_party"


def _score(observed: dict, kind: str, product_name: str) -> int:
    score = 40 if kind == "official_or_commons" else 0
    sources = observed.get("extraction_sources") or []
    if any(s.startswith(("meta:og:image", "jsonld")) for s in sources):
        score += 10
    if observed.get("direct_product_image") or observed.get("gallery_original"):
        score += 10
    caption = str(observed.get("caption") or "").casefold()
    words = [w for w in _TOKEN.findall(product_name.casefold()) if len(w) >= 2]
    if words and sum(w in caption for w in words) * 2 >= len(words):
        score += 10
    score -= 25 * len(observed.get("quality_hints") or [])
    return score


def _fetch_image(image_url: str, referer: str = "") -> tuple[bytes | None, dict]:
    """Call fetch_external_image with referer, staying compatible with 1-arg test doubles."""
    if referer:
        try:
            return fetch_external_image(image_url, referer=referer)
        except TypeError:
            return fetch_external_image(image_url)
    return fetch_external_image(image_url)


def _original_filename(image_url: str) -> str | None:
    name = (image_url or "").split("?", 1)[0].rsplit("/", 1)[-1].strip()
    if not name or _SCRIPT_EXT.search(name):
        return None
    return name


def _extract(url: str, product_name: str) -> list[dict]:
    fetched = default_html_fetcher(url)
    status = fetched.get("status")
    if fetched.get("challenge"):
        raise ConnectionError(_CHALLENGE_REASON)
    if status not in (None, 200):
        raise ConnectionError(f"http_{status}")
    page_url = fetched.get("url") or url
    html = fetched.get("text") or ""
    blocked = challenge_failure(page_url, status or 200, html)
    if blocked:
        raise ConnectionError(blocked["error_type"])
    if is_dcinside_url(page_url):
        post_imgs = extract_post_images(html, page_url, max_images=MAX_CANDIDATES)
        if post_imgs:
            return [
                {
                    "image_url": item["image_url"],
                    "source_page_url": item.get("source_page_url") or page_url,
                    "caption": item.get("alt") or "",
                    "extraction_sources": ["community:post"],
                    "quality_hints": [],
                }
                for item in post_imgs
            ]
    identity = {"model": product_name} if product_name else {}
    rows = next(
        (adapter.extract_candidates for adapter in ADAPTERS if adapter.supports(page_url)),
        extract_image_candidates,
    )(html, page_url, identity)
    return rows


def _failure(url: str, exc: BaseException | str) -> dict:
    reason = exc if isinstance(exc, str) else (str(exc) or type(exc).__name__)
    return {"url": url, "reason": reason[:200]}


def _find_fallback(failures: list[dict], blocked_images: list[dict]) -> dict | None:
    """One hint for every page and image that refused to be read, or None when none did."""
    pages = [f for f in failures if f["reason"] in _BLOCK_REASONS]
    urls = [f["url"] for f in pages]
    urls += [url for hint in blocked_images for url in hint["blocked_urls"]]
    if not urls:
        return None
    challenge = any(f["reason"] == _CHALLENGE_REASON for f in pages) or any(
        hint["reason"] == "bot_challenge" for hint in blocked_images
    )
    return blocked_source_fallback(urls, challenge=challenge)


def _collect(futures: dict[Future, Any], timeout: float) -> tuple[list, list]:
    """Results of the futures that finished within timeout, and the ones that did not."""
    done, pending = wait(futures, timeout=max(timeout, 0))
    finished = [(futures[f], f) for f in done]
    return finished, [futures[f] for f in pending]


def find_page_images(urls: list[str], *, product_name: str = "", limit: int = 5) -> dict:
    """Candidates from up to five pages, ranked official/Commons first, resized copies merged."""
    started = time.monotonic()
    deadline = started + TOTAL_TIMEOUT_SEC
    count = max(1, min(int(limit or 5), MAX_CANDIDATES))
    clean = list(dict.fromkeys(u.strip() for u in urls or [] if str(u or "").strip()))
    failures = [_failure(u, "url_limit") for u in clean[MAX_URLS:]]
    partial = bool(failures)
    clean = clean[:MAX_URLS]
    pool = ThreadPoolExecutor(max_workers=_WORKERS)
    try:
        pages = {pool.submit(_extract, url, product_name): url for url in clean}
        finished, late = _collect(pages, min(PAGE_PHASE_SEC, deadline - time.monotonic()))
        failures += [_failure(url, "timeout") for url in late]
        partial |= bool(late)
        grouped: dict[str, dict] = {}
        for url, future in finished:
            try:
                rows = future.result()
            except Exception as exc:  # one blocked page never stops the others
                failures.append(_failure(url, exc))
                continue
            for order_index, row in enumerate(rows):
                image_url = row.get("image_url") or ""
                if not image_url or image_url.casefold().split("?", 1)[0].endswith(".svg"):
                    continue
                kind = source_type(image_url, row.get("source_page_url") or url, product_name)
                key = canonical_image_key(image_url) or image_url
                score = _score(row, kind, product_name)
                if key not in grouped or score > grouped[key]["score"]:
                    grouped[key] = {
                        "image_url": image_url,
                        "source_page_url": row.get("source_page_url") or url,
                        "alt": str(row.get("caption") or "")[:200],
                        "source_type": kind,
                        "score": score,
                        "_order": order_index,
                    }
        ranked = sorted(grouped.values(), key=lambda c: (-c["score"], c["_order"]))
        to_check = ranked[: min(max(count * 2, count), MAX_CANDIDATES * 2)]
        checks = {
            pool.submit(_fetch_image, c["image_url"], c["source_page_url"]): i
            for i, c in enumerate(to_check)
        }
        done, late_checks = _collect(checks, deadline - time.monotonic())
        partial |= bool(late_checks)
        candidates = []
        blocked_images: list[dict] = []
        for index, future in done:
            candidate = to_check[index]
            try:
                content, check = future.result()
            except Exception:
                continue
            if content is None:
                if check.get("fallback"):
                    blocked_images.append(check["fallback"])
                continue
            width, height = check.get("width") or 0, check.get("height") or 0
            bonus = min(30, (width * height) // 100_000)
            if check.get("status") != "validated":
                bonus -= 20
            item = {
                **{k: v for k, v in candidate.items() if k != "_order"},
                "width": width,
                "height": height,
                "mime": check.get("mime"),
                "score": candidate["score"] + bonus,
            }
            if check.get("status") != "validated":
                item["quality_warning"] = check.get("error_code") or "quality_review_required"
            if candidate["source_type"] == "review_or_third_party":
                item["note"] = _THIRD_PARTY_NOTE
            candidates.append(item)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    candidates.sort(key=lambda c: (c["score"], c["width"] * c["height"]), reverse=True)
    result: dict[str, Any] = {
        "candidates": candidates[:count],
        "failures": failures,
        "partial": partial,
    }
    fallback = _find_fallback(failures, blocked_images)
    if fallback:
        result["fallback"] = fallback
    if not candidates:
        result["next_action"] = (
            fallback["message"]
            if fallback
            else "다른 제조사/리뷰 페이지 URL로 다시 찾거나, 사용자에게 사진 첨부를 요청하세요."
        )
    return result


# Upload.


def _is_chatgpt_file(url: str) -> bool:
    return _host_matches(_host(url), _CHATGPT_FILE_HOSTS)


def _failed(code: str, message: str, **fields) -> dict:
    return {"status": "failed", "error_code": code, "message": message, **fields}


def _public_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme in {"http", "https"}
        and bool(parts.hostname)
        and not (parts.username or parts.password)
    )


def _fallback_field(failure: dict) -> dict:
    return {"fallback": failure["fallback"]} if failure.get("fallback") else {}


_RESULT_FIELDS = (
    "status",
    "error_code",
    "message",
    "filename",
    "url",
    "width",
    "height",
    "mime",
    "provenance_status",
    "upload_status",
    "source_page_url",
)


def _public_result(result: dict) -> dict:
    return {key: result[key] for key in _RESULT_FIELDS if result.get(key) is not None}


def _prepare_external(url: str, *, source: str, note: str) -> PreparedImage | dict:
    """Download and check one web image; a dict is the finished failure report."""
    content, check = _fetch_image(url, referer=source)
    if content is None:
        return _failed(
            check.get("error_code") or "invalid_image",
            check.get("message") or "이미지를 받지 못했습니다.",
            image_url=url,
            **_fallback_field(check),
        )
    provenance = provenance_for_upload(
        {
            "source_page_url": source or url,
            "image_url": url,
            "reuse_basis_type": "product_source",
            "reuse_basis": note,
        }
    )
    return PreparedImage(
        payload={
            "base64": base64.b64encode(content).decode("ascii"),
            "mime": check["mime"],
            "width": check["width"],
            "height": check["height"],
            "filename": _original_filename(url),
        },
        report={"source": "external", "source_page_url": provenance["source_page_url"]},
        provenance=provenance,
    )


def _upload_external_url(
    *,
    session,
    title: str,
    url: str,
    source: str,
    note: str,
) -> dict:
    prepared = _prepare_external(url, source=source, note=note)
    if isinstance(prepared, dict):
        return prepared
    return _public_result(
        upload_and_verify(
            prepared.payload,
            prepared.report,
            page_title=title,
            task_id=UPLOAD_TASK_ID,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=prepared.provenance,
        )
    )


def _upload_batch(
    *,
    session,
    title: str,
    urls: list[str],
    source: str,
    note: str,
) -> dict:
    clean_urls = list(dict.fromkeys(str(u or "").strip() for u in urls if str(u or "").strip()))
    clean_urls = clean_urls[:MAX_BATCH_UPLOAD]
    if not clean_urls:
        return _failed("no_images_found", "추출할 이미지가 없습니다.", source_page_url=source)
    if any(_is_chatgpt_file(u) for u in clean_urls):
        return _failed(
            "use_photo_parameter",
            "ChatGPT 첨부 파일 주소입니다. image_url 대신 photo 파라미터로 첨부 파일을 넘기세요.",
        )

    files: list[dict] = []
    filenames: list[str] = []
    seen_files: set[str] = set()
    failed_count = 0
    blocked: list[dict] = []
    outcomes = upload_batch(
        clean_urls,
        lambda item_url: _prepare_external(item_url, source=source, note=note),
        page_title=title,
        task_id=UPLOAD_TASK_ID,
        wiki_cookies=session.wiki_cookies,
        wiki_username=session.username,
    )
    for item_url, outcome in zip(clean_urls, outcomes, strict=True):
        if isinstance(outcome, Exception):
            report = _failed("upload_error", str(outcome) or "업로드 실패", image_url=item_url)
        elif "image_url" in outcome:
            report = outcome  # the download failed; nothing was uploaded
            if hint := report.pop("fallback", None):
                blocked.append(hint)  # reported once for the whole batch
        else:
            report = _public_result(outcome)
        files.append(report)
        if report.get("status") == "verified" and report.get("filename"):
            fname = str(report["filename"])
            if fname not in seen_files:
                seen_files.add(fname)
                filenames.append(fname)
        else:
            failed_count += 1

    fallback = _find_fallback([], blocked)
    if not filenames:
        return _failed(
            "upload_failed",
            "이미지를 업로드하지 못했습니다.",
            source_page_url=source,
            uploaded_count=0,
            failed_count=failed_count,
            files=files,
            **({"fallback": fallback} if fallback else {}),
        )

    out: dict[str, Any] = {
        "status": "verified",
        "filename": filenames[0],
        "filenames": filenames,
        "gallery_filenames": filenames[1:],
        "uploaded_count": len(filenames),
        "failed_count": failed_count,
        "files": files,
        "source_page_url": source,
    }
    if fallback:
        out["fallback"] = fallback
    if filenames[1:]:
        out["next_action"] = (
            "save_wiki_page(page_title, wikitext=..., photo_filename=filename, "
            "gallery_filenames=gallery_filenames)로 대표 사진과 갤러리를 함께 넣으세요."
        )
    else:
        out["next_action"] = (
            "save_wiki_page(page_title, photo_filename=filename, base_revision_id=...)로 문서에 넣으세요."
        )
    return out


def upload_wiki_image(
    *,
    session,
    page_title: str,
    image_url: str = "",
    image_urls: list[str] | None = None,
    source_page_url: str = "",
    extract_from_source_page: bool = False,
    photo: dict | None = None,
    description: str = "",
) -> dict:
    """Upload one or more images (web URL, URL batch, extracted post photos, or ChatGPT
    attachment) and verify them on the wiki.

    Never edits an article. Filenames avoid collisions by content hash, identical existing
    files are reused, and each File: page records the source URL and SHA-256.
    """
    title = " ".join(str(page_title or "").replace("_", " ").split())
    url = (image_url or "").strip()
    batch = [str(u or "").strip() for u in (image_urls or []) if str(u or "").strip()]
    source = (source_page_url or "").strip()
    if not title:
        return _failed("invalid_request", "page_title이 필요합니다.")
    modes = sum(bool(x) for x in (url, batch, photo, extract_from_source_page))
    if modes != 1:
        return _failed(
            "invalid_request",
            "image_url, image_urls, photo, extract_from_source_page 중 정확히 하나만 주세요.",
        )
    if any(_is_chatgpt_file(value) for value in (url, source) if value):
        return _failed(
            "use_photo_parameter",
            "ChatGPT 첨부 파일 주소입니다. image_url 대신 photo 파라미터로 첨부 파일을 넘기세요.",
        )
    if source and not _public_url(source):
        return _failed("invalid_request", "source_page_url은 공개 http(s) 주소여야 합니다.")
    note = (description or "").strip()

    if extract_from_source_page:
        if not source:
            return _failed(
                "invalid_request",
                "extract_from_source_page=true에는 source_page_url이 필요합니다.",
            )
        extracted, err = fetch_post_images(source, max_images=MAX_BATCH_UPLOAD)
        if err:
            return _failed(
                "source_blocked",
                f"원본 페이지를 읽지 못했습니다: {err['message']}",
                source_page_url=source,
                **_fallback_field(err),
            )
        return _upload_batch(
            session=session,
            title=title,
            urls=[item["image_url"] for item in extracted],
            source=source,
            note=note,
        )

    if batch:
        return _upload_batch(
            session=session,
            title=title,
            urls=batch,
            source=source,
            note=note,
        )

    if photo:
        try:
            payload = download_chatgpt_image(photo)
        except ImageRejected as exc:
            return _failed(exc.error_code, str(exc))
        provenance = {
            "source_page_url": source or "ChatGPT 사용자 첨부",
            "image_url": source or "ChatGPT 사용자 첨부",
            "rights_holder": source_domain(source) if source else session.username,
            "reuse_basis_type": "user_approved" if source else "user_owned",
            "reuse_basis": note or "사용자가 대화에서 제공한 대표 이미지",
            "rights_status": "attributed",
            "license_name": "",
            "license_url": "",
            "attribution_text": "",
        }
        result = upload_and_verify(
            payload,
            {"source": "user_upload", "source_page_url": provenance["source_page_url"]},
            page_title=title,
            task_id=UPLOAD_TASK_ID,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=provenance,
        )
        out = _public_result(result)
    else:
        out = _upload_external_url(
            session=session,
            title=title,
            url=url,
            source=source,
            note=note,
        )

    if out.get("status") == "verified":
        out["next_action"] = (
            "save_wiki_page(page_title, photo_filename=filename, base_revision_id=...)로 문서에 넣으세요."
        )
    return out
