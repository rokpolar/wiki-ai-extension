"""사용자 임시저장(보관함) — 메타데이터는 Redis, 이미지 바이트는 파일시스템에 둔다.

생성용(generate)·수정용(append) 두 종류가 있고 종류별로 따로 조회한다.
접근은 소유자 또는 운영자만 가능하며, 권한 판단 결과(is_admin)는 호출부가 넘긴다.
"""

from __future__ import annotations

import mimetypes
import secrets
import shutil
import time
from pathlib import Path

from app.content.images import SAFE_IMAGE_MIMES
from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.storage.common import dump_json, load_json

DRAFT_TYPE_GENERATE = "generate"
DRAFT_TYPE_APPEND = "append"
DRAFT_TYPES = (DRAFT_TYPE_GENERATE, DRAFT_TYPE_APPEND)


class DraftNotFound(LookupError):
    pass


class DraftLimitReached(ValueError):
    pass


# ─── 파일 경로 ─────────────────────────────────────────────────────────────


def _safe_segment(value: str) -> str:
    """경로 조각에서 영숫자·-·_ 외의 문자를 모두 _로 바꿔 경로 이탈을 막는다."""
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value) or "_"


def _draft_dir(username: str, draft_id: str) -> Path:
    return Path(settings.DRAFT_STORAGE_ROOT) / _safe_segment(username) / _safe_segment(draft_id)


def _image_path(username: str, draft_id: str, image_id: str, filename: str) -> Path:
    suffix = Path(filename).suffix.lower()
    if not suffix or len(suffix) > 8 or not suffix[1:].isalnum():
        suffix = mimetypes.guess_extension("image/jpeg") or ".jpg"
    return _draft_dir(username, draft_id) / f"{_safe_segment(image_id)}{suffix}"


def _delete_files(username: str, draft_id: str) -> None:
    shutil.rmtree(_draft_dir(username, draft_id), ignore_errors=True)


def _write_images(
    username: str,
    draft_id: str,
    *,
    ai_images: list[dict],
    representative_image: dict | None,
) -> list[dict]:
    """이미지 바이트를 파일로 쓰고 레코드에 담을 이미지 메타 목록을 반환한다."""
    target = _draft_dir(username, draft_id)
    target.mkdir(parents=True, exist_ok=True)

    tagged = [(image, "ai") for image in ai_images]
    if representative_image:
        tagged.append((representative_image, "representative"))

    written: list[dict] = []
    for image, role in tagged:
        image_id = secrets.token_urlsafe(10)
        filename = image.get("filename") or f"{role}.jpg"
        _image_path(username, draft_id, image_id, filename).write_bytes(image["content"])
        written.append(
            {
                "image_id": image_id,
                "filename": filename,
                "mime": image.get("mime") or "application/octet-stream",
                "role": role,
                "size": len(image["content"]),
            }
        )
    return written


# ─── 조회 ──────────────────────────────────────────────────────────────────


def _load(draft_id: str) -> dict | None:
    return load_json(get_redis(), keys.draft(draft_id))


def get_accessible_draft(draft_id: str, *, username: str, is_admin: bool) -> dict | None:
    """소유자이거나 운영자일 때만 임시저장 레코드를 반환한다."""
    draft = _load(draft_id)
    if not draft or not username:
        return None
    if draft.get("username") != username and not is_admin:
        return None
    return draft


def list_user_drafts(username: str, draft_type: str | None = None) -> list[dict]:
    """사용자 본인의 임시저장 목록(최신순). draft_type을 주면 해당 종류만."""
    draft_ids = get_redis().zrevrange(
        keys.drafts_by_user(username), 0, settings.DRAFT_MAX_PER_USER - 1
    )
    items = []
    for draft_id in draft_ids:
        draft = _load(draft_id)
        if not draft or draft.get("username") != username:
            continue
        if draft_type and draft.get("draft_type", DRAFT_TYPE_GENERATE) != draft_type:
            continue
        items.append(draft_list_item(draft))
    return items


def draft_list_item(draft: dict) -> dict:
    return {
        "draft_id": draft["draft_id"],
        "draft_type": draft.get("draft_type", DRAFT_TYPE_GENERATE),
        "label": draft.get("label") or draft.get("page_title") or "제목 없음",
        "page_title": draft.get("page_title", ""),
        "template_name": draft.get("template_name", ""),
        "image_count": len(draft.get("images") or []),
        "created_at": draft.get("created_at"),
        "updated_at": draft.get("updated_at"),
        "username": draft.get("username"),
    }


def draft_detail(draft: dict) -> dict:
    return {
        **draft_list_item(draft),
        "template_custom": draft.get("template_custom", ""),
        "text": draft.get("text", ""),
        "instruction": draft.get("instruction", ""),
        "images": draft.get("images") or [],
    }


def get_image_file(draft: dict, image_id: str) -> tuple[Path, str] | None:
    """임시저장 레코드에서 이미지 파일 경로와 MIME을 찾는다."""
    for image in draft.get("images") or []:
        if image.get("image_id") != image_id:
            continue
        path = _image_path(
            draft["username"], draft["draft_id"], image_id, image.get("filename", "image.jpg")
        )
        mime = image.get("mime")
        # 허용된 이미지 형식만 내려준다 (저장 당시 검증을 우회한 레코드 대비)
        if path.exists() and mime in SAFE_IMAGE_MIMES:
            return path, mime
        return None
    return None


# ─── 저장·삭제 ─────────────────────────────────────────────────────────────


def _live_draft_count(username: str) -> int:
    """TTL로 사라진 임시저장을 인덱스에서 정리한 뒤 남은 개수를 센다."""
    client = get_redis()
    index_key = keys.drafts_by_user(username)
    stale = [d for d in client.zrange(index_key, 0, -1) if not client.exists(keys.draft(d))]
    if stale:
        client.zrem(index_key, *stale)
    return client.zcard(index_key)


def save_draft(
    *,
    username: str,
    is_admin: bool,
    draft_id: str | None,
    draft_type: str,
    fields: dict,
    ai_images: list[dict],
    representative_image: dict | None,
) -> dict:
    """임시저장을 새로 만들거나 갱신한다. 이미지는 매번 통째로 교체한다.

    Raises:
        DraftNotFound: 갱신할 draft_id가 없거나 접근 권한이 없을 때.
        DraftLimitReached: 새로 만들 때 사용자 보관 한도를 넘었을 때.
    """
    client = get_redis()
    now = time.time()
    label = fields.get("label") or fields.get("page_title") or "제목 없음"

    if draft_id:
        record = get_accessible_draft(draft_id, username=username, is_admin=is_admin)
        if not record:
            raise DraftNotFound(draft_id)
        _delete_files(record["username"], draft_id)
        record.update(fields, draft_type=draft_type, label=label, updated_at=now)
    else:
        if _live_draft_count(username) >= settings.DRAFT_MAX_PER_USER:
            raise DraftLimitReached(username)
        draft_id = secrets.token_urlsafe(12)
        record = {
            "draft_id": draft_id,
            "username": username,
            "draft_type": draft_type,
            "created_at": now,
            "updated_at": now,
            **fields,
            "label": label,
        }

    record["images"] = _write_images(
        record["username"],
        draft_id,
        ai_images=ai_images,
        representative_image=representative_image,
    )

    ttl = settings.DRAFT_TTL_SEC
    index_key = keys.drafts_by_user(record["username"])
    pipe = client.pipeline()
    pipe.setex(keys.draft(draft_id), ttl, dump_json(record))
    pipe.zadd(index_key, {draft_id: now})
    pipe.expire(index_key, ttl)
    pipe.execute()
    return draft_detail(record)


def delete_draft(draft: dict) -> None:
    client = get_redis()
    client.delete(keys.draft(draft["draft_id"]))
    client.zrem(keys.drafts_by_user(draft["username"]), draft["draft_id"])
    _delete_files(draft["username"], draft["draft_id"])
