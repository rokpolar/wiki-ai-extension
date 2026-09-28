"""파일 업로드 — 대표 이미지·갤러리 이미지를 사용자 권한으로 위키에 올린다."""

from __future__ import annotations

import base64
import io
import logging
import re
import time
import unicodedata

import mwclient
import mwclient.errors

from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.site import user_site

logger = logging.getLogger(__name__)

REPRESENTATIVE_IMAGE_PARAM_CANDIDATES = (
    "사진",
    "대표사진",
    "대표 사진",
    "image",
    "photo",
    "썸네일",
)
DEFAULT_IMAGE_PARAM = "사진"
_MAX_FILENAME = 240
_MIME_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}


def find_representative_image_param(templatedata: dict | None) -> str:
    """TemplateData에서 대표 이미지 파라미터 이름을 찾는다. 없으면 '사진'."""
    params = (templatedata or {}).get("params") or {}
    for name in REPRESENTATIVE_IMAGE_PARAM_CANDIDATES:
        if name in params:
            return name
    for name in params:
        if "사진" in name or name.casefold() in {"image", "photo", "thumbnail"}:
            return name
    return DEFAULT_IMAGE_PARAM


def _safe_filename_part(text: str) -> str:
    """업로드 API가 거부하지 않도록 파일명 조각에서 제어문자·특수문자를 정리한다."""
    normalized = unicodedata.normalize("NFC", text or "")
    cleaned = "".join(ch for ch in normalized if unicodedata.category(ch)[0] != "C")
    return re.sub(r"[^\w.\-가-힣]+", "_", cleaned).strip("._ ") or "image"


def sanitize_upload_filename(
    page_title: str,
    mime: str,
    original_filename: str | None = None,
    *,
    task_id: str | None = None,
) -> str:
    """위키 업로드 파일명을 만든다. 원본 파일명이 있으면 그것을, 없으면 제목 기반 이름을 쓴다."""
    if original_filename:
        base = _safe_filename_part(original_filename.rsplit("/", 1)[-1])
        if "." in base:
            return base[:_MAX_FILENAME]

    slug = _safe_filename_part(page_title.strip())
    # 비ASCII 제목은 API normalization 경고를 피하기 위해 안전한 이름을 쓴다
    if not slug.isascii() or not re.fullmatch(r"[\w.\-]+", slug):
        slug = f"ai_doc_{(task_id or '')[:8] or int(time.time())}"
    return f"{slug}.{_MIME_EXTENSIONS.get(mime, 'jpg')}"[:_MAX_FILENAME]


def _upload(site: mwclient.Site, image: dict, filename: str, comment: str) -> None:
    site.upload(
        io.BytesIO(base64.b64decode(image["base64"])),
        filename=filename,
        comment=comment,
        ignore=True,
    )


def _api_error_detail(exc: mwclient.errors.APIError) -> str:
    return exc.args[1] if len(exc.args) > 1 else str(exc)


def upload_representative_image(
    image: dict,
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> str | None:
    """대표 이미지를 올리고 파일명을 반환한다. 위키 세션이 없으면 None."""
    if not wiki_cookies:
        return None
    filename = sanitize_upload_filename(
        page_title, image.get("mime", "image/jpeg"), image.get("filename"), task_id=task_id
    )
    comment = f"AI extension 대표 이미지 [{wiki_username or '?'}] (task={task_id})"
    try:
        _upload(user_site(wiki_cookies), image, filename, comment)
    except mwclient.errors.APIError as exc:
        raise WikiPermissionError(f"대표 이미지 업로드 실패: {_api_error_detail(exc)}") from exc
    return filename


def _gallery_filename(
    image: dict, page_title: str, index: int, task_id: str, taken: set[str]
) -> str:
    filename = sanitize_upload_filename(
        f"{page_title} {index + 1}",
        image.get("mime", "image/jpeg"),
        image.get("filename"),
        task_id=task_id,
    )
    if filename not in taken:
        return filename
    base, _, ext = filename.rpartition(".")
    return f"{base}_{index + 1}.{ext}" if base else f"{filename}_{index + 1}"


def upload_gallery_images(
    images: list[dict],
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> list[str]:
    """추가 이미지를 올리고 성공한 파일명 목록을 반환한다. 한 장이 실패해도 나머지는 계속한다."""
    if not images or not wiki_cookies:
        return []
    site = user_site(wiki_cookies)
    comment = f"AI extension 추가 이미지 [{wiki_username or '?'}] (task={task_id})"
    uploaded: list[str] = []
    for index, image in enumerate(images):
        filename = _gallery_filename(image, page_title, index, task_id, set(uploaded))
        try:
            _upload(site, image, filename, comment)
            uploaded.append(filename)
        except mwclient.errors.APIError as exc:
            logger.warning("갤러리 이미지 업로드 실패 (%s): %s", filename, _api_error_detail(exc))
    return uploaded
