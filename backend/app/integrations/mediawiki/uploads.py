"""파일 업로드 — 대표 이미지·갤러리 이미지를 사용자 권한으로 위키에 올린다.

기존 파일을 덮어쓰지 않는다.
- 파일명에 이미지 내용의 해시를 넣어, 서로 다른 이미지가 같은 이름을 쓰지 않게 한다.
- 업로드 경고를 무시(ignorewarnings)하지 않는다. 같은 이름의 파일이 이미 있으면
  내용이 같을 때만 그 파일을 재사용하고, 다르면 새 이름으로 다시 시도한다.
- 같은 내용의 파일이 다른 이름으로 이미 있으면 새로 올리지 않고 그 파일을 쓴다.
- 삭제된 적이 있는 파일·이름 등 그 밖의 경고는 업로드 실패로 처리한다.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import re
import secrets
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
# MediaWiki 파일명 한도는 255바이트다. 확장자·해시·재시도 접미사 여유를 둔다.
_MAX_FILENAME_BYTES = 200
_MAX_STEM_CHARS = 80
_HASH_CHARS = 12
_MAX_NAME_ATTEMPTS = 3
_MIME_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}
# 같은 이름의 다른 파일이 있다 — 덮어쓰지 않고 새 이름으로 다시 시도한다
_NAME_TAKEN_WARNINGS = frozenset({"exists", "exists-normalized", "page-exists"})
# 파일명 자체가 문제다 (DSC_ 같은 금지 접두사, 썸네일처럼 보이는 이름 등) — 안전한 이름으로 다시 시도
_BAD_NAME_WARNINGS = frozenset({"bad-prefix", "thumb", "thumb-name", "badfilename"})
# 같은 이름·같은 내용의 파일이 이미 있다
_IDENTICAL_WARNINGS = frozenset({"nochange", "no-change"})
_RETRYABLE_WARNINGS = _NAME_TAKEN_WARNINGS | _BAD_NAME_WARNINGS | {"duplicateversions"}


class UploadRejected(Exception):
    """위키가 경고를 돌려줘 업로드하지 않았다 (덮어쓰기·삭제 이력 등)."""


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


def _stem(page_title: str, original_filename: str | None, task_id: str | None) -> str:
    if original_filename:
        base = original_filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        base = base.rsplit(".", 1)[0] if "." in base else base
        stem = _safe_filename_part(base)
        if stem != "image":
            return stem[:_MAX_STEM_CHARS]
    slug = _safe_filename_part(page_title.strip())
    # 비ASCII 제목은 API normalization 경고를 피하기 위해 안전한 이름을 쓴다
    if not slug.isascii() or not re.fullmatch(r"[\w.\-]+", slug):
        slug = f"ai_doc_{(task_id or '')[:8]}".rstrip("_")
    return slug[:_MAX_STEM_CHARS]


def _fit_bytes(stem: str, suffix: str) -> str:
    while stem and len(f"{stem}{suffix}".encode()) > _MAX_FILENAME_BYTES:
        stem = stem[:-1]
    return f"{stem.rstrip('._-') or 'image'}{suffix}"


def sanitize_upload_filename(
    page_title: str,
    mime: str,
    original_filename: str | None = None,
    *,
    content: bytes,
    task_id: str | None = None,
) -> str:
    """위키 업로드 파일명 — `<원본 이름 또는 제목>_<내용 해시>.<MIME 확장자>`.

    내용 해시가 들어가므로 서로 다른 이미지가 같은 이름을 갖지 않는다. 확장자는 원본
    파일명이 아니라 실제 MIME으로 정한다 (위키의 확장자·내용 불일치 거부 방지).
    """
    digest = hashlib.sha256(content).hexdigest()[:_HASH_CHARS]
    ext = _MIME_EXTENSIONS.get(mime, "jpg")
    return _fit_bytes(_stem(page_title, original_filename, task_id), f"_{digest}.{ext}")


def _with_random_suffix(filename: str) -> str:
    base, _, ext = filename.rpartition(".")
    return _fit_bytes(base, f"_{secrets.token_hex(3)}.{ext}")


def _fallback_name(filename: str) -> str:
    """원본 이름을 버리고 `ai_doc_<해시>_<난수>.<확장자>`로 바꾼다."""
    base, _, ext = filename.rpartition(".")
    digest = base.rsplit("_", 1)[-1] if "_" in base else secrets.token_hex(6)
    return f"ai_doc_{digest}_{secrets.token_hex(3)}.{ext}"


def _upload_result(response: dict | None) -> dict:
    """mwclient는 일반 업로드면 upload 객체를, 분할 업로드면 전체 응답을 돌려준다."""
    response = response or {}
    return response.get("upload", response) if isinstance(response, dict) else {}


def _duplicate_name(warnings: dict) -> str | None:
    duplicates = warnings.get("duplicate")
    if isinstance(duplicates, dict):
        duplicates = list(duplicates.values())
    if isinstance(duplicates, list) and duplicates:
        name = str(duplicates[0]).strip()
        return name.split(":", 1)[1] if name.lower().startswith(("file:", "파일:")) else name
    return None


def _upload(site: mwclient.Site, content: bytes, filename: str, comment: str) -> str:
    """덮어쓰지 않고 업로드한다 (ignorewarnings 없음). 실제로 쓰게 된 위키 파일명을 반환한다."""
    name = filename
    for _ in range(_MAX_NAME_ATTEMPTS):
        result = _upload_result(
            site.upload(io.BytesIO(content), filename=name, comment=comment, ignore=False)
        )
        status = result.get("result")
        if status == "Success":
            return str(result.get("filename") or name)
        if status != "Warning":
            raise UploadRejected(f"알 수 없는 업로드 응답: {status or result}")

        warnings = set((result.get("warnings") or {}).keys())
        if warnings & _IDENTICAL_WARNINGS:
            # 같은 이름·같은 내용의 파일이 이미 있다 — 새 판을 만들지 않고 그대로 쓴다
            return name
        if warnings == {"duplicate"}:
            # 같은 내용의 파일이 다른 이름으로 이미 있다 — 그 파일을 쓴다
            if existing := _duplicate_name(result.get("warnings") or {}):
                return existing
        if warnings and warnings <= _RETRYABLE_WARNINGS | {"duplicate"}:
            # 이름만 문제다 — 기존 파일을 건드리지 않고 다른 이름으로 다시 시도한다
            if warnings & _BAD_NAME_WARNINGS:
                name = _fallback_name(filename)
            else:
                name = _with_random_suffix(filename)
            continue
        # 삭제 이력(was-deleted·duplicate-archive) 등 — 자동으로 우회하지 않는다
        raise UploadRejected(f"위키가 업로드를 거부했습니다 (경고: {', '.join(sorted(warnings))})")
    raise UploadRejected(f"'{filename}'과 겹치지 않는 파일명을 찾지 못했습니다.")


def _api_error_detail(exc: mwclient.errors.APIError) -> str:
    return exc.args[1] if len(exc.args) > 1 else str(exc)


def _decode(image: dict) -> bytes:
    return base64.b64decode(image.get("base64") or "")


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
    content = _decode(image)
    filename = sanitize_upload_filename(
        page_title,
        image.get("mime", "image/jpeg"),
        image.get("filename"),
        content=content,
        task_id=task_id,
    )
    comment = f"AI extension 대표 이미지 [{wiki_username or '?'}] (task={task_id})"
    try:
        return _upload(user_site(wiki_cookies), content, filename, comment)
    except mwclient.errors.APIError as exc:
        raise WikiPermissionError(f"대표 이미지 업로드 실패: {_api_error_detail(exc)}") from exc
    except UploadRejected as exc:
        raise WikiPermissionError(f"대표 이미지 업로드 실패: {exc}") from exc


def _gallery_error_code(exc: Exception) -> str:
    """위키가 경고로 거절했으면 upload_warning, 권한·API 오류는 upload_denied."""
    return "upload_warning" if isinstance(exc, UploadRejected) else "upload_denied"


def upload_gallery_reports(
    images: list[dict],
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> list[dict]:
    """갤러리 이미지를 한 장씩 올리고 파일별 상태를 반환한다. 한 장의 실패로 멈추지 않는다."""
    if not images or not wiki_cookies:
        return []
    site = user_site(wiki_cookies)
    comment = f"AI extension 추가 이미지 [{wiki_username or '?'}] (task={task_id})"
    reports: list[dict] = []
    seen: set[str] = set()
    for index, image in enumerate(images):
        content = _decode(image)
        filename = sanitize_upload_filename(
            f"{page_title} {index + 1}",
            image.get("mime", "image/jpeg"),
            image.get("filename"),
            content=content,
            task_id=task_id,
        )
        try:
            name = _upload(site, content, filename, comment)
        except (mwclient.errors.APIError, UploadRejected, WikiPermissionError) as exc:
            logger.warning("갤러리 이미지 업로드 실패 (%s): %s", filename, exc)
            reports.append(
                {
                    "status": "failed",
                    "error_code": _gallery_error_code(exc),
                    "filename": None,
                }
            )
            continue
        if not name:
            reports.append({"status": "failed", "error_code": "upload_denied", "filename": None})
            continue
        if name in seen:
            reports.append({"status": "reused", "error_code": None, "filename": name})
            continue
        seen.add(name)
        reports.append({"status": "uploaded", "error_code": None, "filename": name})
    return reports


def upload_gallery_images(
    images: list[dict],
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
) -> list[str]:
    """추가 이미지를 올리고 성공한 파일명 목록을 반환한다. 한 장이 실패해도 나머지는 계속한다."""
    return [
        item["filename"]
        for item in upload_gallery_reports(
            images,
            page_title=page_title,
            task_id=task_id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )
        if item.get("filename")
    ]
