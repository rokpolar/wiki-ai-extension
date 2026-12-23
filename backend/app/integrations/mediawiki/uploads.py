"""Upload representative/gallery images with user permissions; never overwrite existing files.
Include a content hash in names. Never ignore upload warnings. Reuse an existing same-name
file only when bytes match; retry a different name otherwise. Reuse identical files under
other names without another upload. Treat other warnings, including deleted files/names, as
upload failures.
"""

from __future__ import annotations

import base64
import hashlib
import html
import io
import logging
import re
import secrets
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager

import mwclient
import mwclient.errors

from app.core.timeutil import utc_date
from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.revisions import get_page_snapshot, update_page
from app.integrations.mediawiki.site import assert_can_edit, user_site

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
# MediaWiki filenames allow 255 bytes; reserve space for extension, hash and retry suffixes.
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
# A different file has the same name; retry with another name without overwriting.
_NAME_TAKEN_WARNINGS = frozenset({"exists", "exists-normalized", "page-exists"})
# The name is invalid (for example DSC_ or thumbnail-like prefixes); retry with a safe name.
_BAD_NAME_WARNINGS = frozenset({"bad-prefix", "thumb", "thumb-name", "badfilename"})
# The same name and content already exist.
_IDENTICAL_WARNINGS = frozenset({"nochange", "no-change"})
_RETRYABLE_WARNINGS = _NAME_TAKEN_WARNINGS | _BAD_NAME_WARNINGS | {"duplicateversions"}


# Check dates change on repeated writes; exclude them from provenance equality.
_RECORD_DATE_LINE = "* 확인일:"
_RECORD_HASH_LINE = "* SHA256:"
_RECORD_RIGHTS_LINES = (
    "* 저작자/권리자:",
    "* 라이선스:",
    "* 라이선스 URL:",
    "* 이용 근거:",
    "* 저작자 표시:",
)
PROVENANCE_ERRORS = {
    "failed": "provenance_write_failed",
    "review_required": "provenance_review_required",
}
UPLOADABLE_RIGHTS_STATUSES = frozenset({"verified", "attributed"})


class UploadRejected(Exception):
    """The Wiki refused an upload with a warning, such as overwrite or deletion history."""


class ProvenanceConflict(Exception):
    """Existing file provenance has different rights evidence; do not overwrite or append
    automatically.
    """


class UserSites:
    """One logged-in Site for consecutive uploads by one user, instead of a login check, token
    and siteinfo read for every file.

    Login and edit rights are checked again before each reuse. After any failure the next file
    gets a new Site, so files stay as independent as with a Site each. Not for concurrent use,
    and never shared between users or requests.
    """

    def __init__(self, wiki_cookies: dict | None):
        self._cookies = wiki_cookies
        self._idle: mwclient.Site | None = None

    @contextmanager
    def site(self) -> Iterator[mwclient.Site]:
        site, self._idle = self._idle, None
        if site is None:
            site = user_site(self._cookies or {})
        else:
            assert_can_edit(site)
        yield site
        self._idle = site


def template_image_param(templatedata: dict | None) -> str | None:
    """Return the template's representative image parameter, or None when TemplateData defines
    params without any image parameter. Falls back to DEFAULT_IMAGE_PARAM only when TemplateData
    is missing."""
    params = (templatedata or {}).get("params") or {}
    if not params:
        return DEFAULT_IMAGE_PARAM
    for name in REPRESENTATIVE_IMAGE_PARAM_CANDIDATES:
        if name in params:
            return name
    for name in params:
        if "사진" in name or name.casefold() in {"image", "photo", "thumbnail"}:
            return name
    return None


def find_representative_image_param(templatedata: dict | None) -> str:
    """Find the representative image parameter in TemplateData; default to the localized photo
    parameter.
    """
    params = (templatedata or {}).get("params") or {}
    for name in REPRESENTATIVE_IMAGE_PARAM_CANDIDATES:
        if name in params:
            return name
    for name in params:
        if "사진" in name or name.casefold() in {"image", "photo", "thumbnail"}:
            return name
    return DEFAULT_IMAGE_PARAM


def _safe_filename_part(text: str) -> str:
    """Remove control/special characters that the upload API rejects from a filename component."""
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
    # Use safe names for non-ASCII titles to avoid API normalization warnings.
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
    """Build <original name or title>_<content hash>.<MIME extension>. Hashes prevent name
    collisions between different images. Derive the extension from actual MIME rather than
    the supplied filename to avoid extension/content mismatches.
    """
    digest = hashlib.sha256(content).hexdigest()[:_HASH_CHARS]
    ext = _MIME_EXTENSIONS.get(mime, "jpg")
    return _fit_bytes(_stem(page_title, original_filename, task_id), f"_{digest}.{ext}")


def _with_random_suffix(filename: str) -> str:
    base, _, ext = filename.rpartition(".")
    return _fit_bytes(base, f"_{secrets.token_hex(3)}.{ext}")


def _fallback_name(filename: str) -> str:
    """Replace the original name with ai_doc_<hash>_<random>.<extension>."""
    base, _, ext = filename.rpartition(".")
    digest = base.rsplit("_", 1)[-1] if "_" in base else secrets.token_hex(6)
    return f"ai_doc_{digest}_{secrets.token_hex(3)}.{ext}"


def _upload_result(response: dict | None) -> dict:
    """Normalize mwclient's upload object for ordinary uploads or full response for chunked
    uploads.
    """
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


def _upload(
    site: mwclient.Site,
    content: bytes,
    filename: str,
    comment: str,
    description: str | None = None,
    upload_state: dict | None = None,
) -> str:
    """Upload without overwrite or ignorewarnings; return the actual Wiki filename."""
    name = filename
    for _ in range(_MAX_NAME_ATTEMPTS):
        result = _upload_result(
            site.upload(
                io.BytesIO(content),
                filename=name,
                comment=comment,
                ignore=False,
                **({"description": description} if description is not None else {}),
            )
        )
        status = result.get("result")
        if status == "Success":
            if upload_state is not None:
                upload_state["status"] = "uploaded"
            return str(result.get("filename") or name)
        if status != "Warning":
            raise UploadRejected(f"알 수 없는 업로드 응답: {status or result}")

        warnings = set((result.get("warnings") or {}).keys())
        if warnings and warnings <= _IDENTICAL_WARNINGS:
            if upload_state is not None:
                upload_state["status"] = "reused"
            # Reuse the same-name, same-content file without creating a new revision.
            return name
        if warnings == {"duplicate"}:
            # Identical content exists under another name; reuse that file.
            if existing := _duplicate_name(result.get("warnings") or {}):
                if upload_state is not None:
                    upload_state["status"] = "reused"
                return existing
        if warnings and warnings <= _RETRYABLE_WARNINGS | {"duplicate"}:
            # Only the name is invalid; retry another name without changing existing files.
            if warnings & _BAD_NAME_WARNINGS:
                name = _fallback_name(filename)
            else:
                name = _with_random_suffix(filename)
            continue
        # Do not bypass deletion-history warnings such as was-deleted or duplicate-archive.
        raise UploadRejected(f"위키가 업로드를 거부했습니다 (경고: {', '.join(sorted(warnings))})")
    raise UploadRejected(f"'{filename}'과 겹치지 않는 파일명을 찾지 못했습니다.")


def _api_error_detail(exc: mwclient.errors.APIError) -> str:
    return exc.args[1] if len(exc.args) > 1 else str(exc)


def _decode(image: dict) -> bytes:
    return base64.b64decode(image.get("base64") or "")


def provenance_state(description: str, wikitext: str) -> str:
    """Return present, missing or conflict for file-description provenance."""
    lines = set((wikitext or "").splitlines())
    wanted = [line for line in description.splitlines() if not line.startswith(_RECORD_DATE_LINE)]
    if all(line in lines for line in wanted):
        return "present"
    same_file = any(line.startswith(_RECORD_HASH_LINE) and line in lines for line in wanted)
    rights = [line for line in wanted if line.startswith(_RECORD_RIGHTS_LINES)]
    if same_file and any(line not in lines for line in rights):
        return "conflict"
    return "missing"


def provenance_wikitext(
    page_title: str, provenance: dict, content: bytes | None = None, *, sha256: str = ""
) -> str:
    """Use plain wikitext without new templates; escape all external input as literals."""

    def literal(value):
        return (
            html.escape(str(value or ""), quote=True)
            .replace("[", "&#91;")
            .replace("]", "&#93;")
            .replace("{", "&#123;")
            .replace("}", "&#125;")
            .replace("|", "&#124;")
            .replace("\n", " ")
            .replace("\r", " ")
        )

    values = {
        "대상 제품": page_title,
        "원본 출처": provenance["source_page_url"],
        "원본 이미지": provenance["image_url"],
        "저작자/권리자": provenance["rights_holder"],
        "라이선스": provenance.get("license_name") or provenance["reuse_basis_type"],
        "라이선스 URL": provenance.get("license_url"),
        "이용 근거": provenance["reuse_basis"],
        "저작자 표시": provenance.get("attribution_text"),
        "변경 여부": provenance.get("changes", "none"),
        "확인일": utc_date(),
        "SHA256": hashlib.sha256(content).hexdigest() if content is not None else sha256,
    }
    return "== 파일 정보 ==\n" + "\n".join(
        f"* {key}: {literal(value)}" for key, value in values.items()
    )


def _ensure_provenance(
    name: str, description: str, *, wiki_cookies: dict, wiki_username: str
) -> bool:
    """Reread and verify provenance. Preserve duplicate-file descriptions and append with a
    revision lock.
    """
    current = get_page_snapshot(f"File:{name}", wiki_cookies=wiki_cookies)
    state = provenance_state(description, current.wikitext)
    if state == "present":
        return True
    if state == "conflict":
        raise ProvenanceConflict(name)
    if not current.exists or current.revision_id is None:
        return False
    saved = update_page(
        f"File:{name}",
        current.wikitext.rstrip() + "\n\n" + description,
        base_revision_id=current.revision_id,
        summary="이미지 출처 및 재사용 근거 기록",
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
    )
    return provenance_state(description, saved.wikitext) == "present"


def _name_tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9가-힣]+", (text or "").casefold()) if len(t) >= 2}


def upload_representative_image(
    image: dict,
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
    provenance: dict | None = None,
    sites: UserSites | None = None,
) -> str | dict | None:
    """Legacy calls return str/None; provenance calls return filename and separate
    description-write status. External candidates must supply verified provenance.
    Attachments retain nullable provenance. A batch passes sites to share one login.
    """
    if not wiki_cookies:
        return None
    content = _decode(image)
    original = image.get("filename")
    if provenance is not None:
        model = _safe_filename_part(page_title)
        if not original:
            original = model
        else:
            orig_stem = original.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].rsplit(".", 1)[0]
            model_tokens = _name_tokens(page_title)
            orig_tokens = _name_tokens(orig_stem)
            if model.casefold() in _safe_filename_part(orig_stem).casefold():
                pass
            elif model_tokens and len(model_tokens & orig_tokens) * 2 >= len(model_tokens):
                original = model
            else:
                original = f"{model}_{original}"
    filename = sanitize_upload_filename(
        page_title,
        image.get("mime", "image/jpeg"),
        original,
        content=content,
        task_id=task_id,
    )
    comment = f"AI extension 대표 이미지 [{wiki_username or '?'}] (task={task_id})"
    description = None
    if provenance is not None:
        if provenance.get("rights_status") not in UPLOADABLE_RIGHTS_STATUSES or any(
            not provenance.get(key)
            for key in (
                "source_page_url",
                "image_url",
                "rights_holder",
                "reuse_basis",
                "reuse_basis_type",
            )
        ):
            raise WikiPermissionError("외부 이미지 출처 또는 권리 정보가 부족합니다.")
        description = provenance_wikitext(page_title, provenance, content)
    try:
        upload_state = {}
        with (sites or UserSites(wiki_cookies)).site() as site:
            name = _upload(site, content, filename, comment, description, upload_state)
        if description is None:
            return name
        try:
            written = _ensure_provenance(
                name, description, wiki_cookies=wiki_cookies, wiki_username=wiki_username
            )
        except Exception:
            # File bytes may already exist; report partial failure without leaking cookies/URLs.
            written = False
        return {
            "filename": name,
            "upload_status": upload_state["status"],
            "provenance_status": "written" if written else "failed",
        }
    except mwclient.errors.APIError as exc:
        raise WikiPermissionError(f"대표 이미지 업로드 실패: {_api_error_detail(exc)}") from exc
    except (UploadRejected, mwclient.errors.InsufficientPermission) as exc:
        raise WikiPermissionError(f"대표 이미지 업로드 실패: {exc}") from exc


def _gallery_error_code(exc: Exception) -> str:
    """Map Wiki warning rejection to upload_warning; permission/API failures to upload_denied."""
    return "upload_warning" if isinstance(exc, UploadRejected) else "upload_denied"


def upload_gallery_reports(
    images: list[dict],
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
    sites: UserSites | None = None,
) -> list[dict]:
    """Upload gallery images independently and return per-file results; continue after one
    failure. Callers that upload one image per call pass sites to share one login.
    """
    if not images or not wiki_cookies:
        return []
    with (sites or UserSites(wiki_cookies)).site() as site:
        return _gallery_reports(
            site, images, page_title=page_title, task_id=task_id, wiki_username=wiki_username
        )


def _gallery_reports(
    site: mwclient.Site,
    images: list[dict],
    *,
    page_title: str,
    task_id: str,
    wiki_username: str | None,
) -> list[dict]:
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
    """Upload additional images and return successful filenames; continue after one failure."""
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
