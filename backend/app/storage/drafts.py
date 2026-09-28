"""Per-user generate form drafts with filesystem image storage."""

from __future__ import annotations

import json
import mimetypes
import secrets
import shutil
import time
from pathlib import Path

import redis

from app.core.config import settings
from app.services.auth import is_queue_admin

DRAFT_KEY_PREFIX = "ai_extension:draft:"
USER_DRAFTS_PREFIX = "ai_extension:drafts:user:"
DRAFT_TYPE_GENERATE = "generate"
DRAFT_TYPE_APPEND = "append"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _draft_key(draft_id: str) -> str:
    return f"{DRAFT_KEY_PREFIX}{draft_id}"


def _user_drafts_key(username: str) -> str:
    return f"{USER_DRAFTS_PREFIX}{username}"


def _now() -> float:
    return time.time()


def _safe_segment(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value)


def storage_root() -> Path:
    root = Path(settings.DRAFT_STORAGE_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    return root


def draft_dir(username: str, draft_id: str) -> Path:
    return storage_root() / _safe_segment(username) / _safe_segment(draft_id)


def can_access_draft(session: dict, draft: dict) -> bool:
    username = session.get("username")
    if not username:
        return False
    owner = draft.get("username")
    return owner == username or is_queue_admin(username)


def _load(draft_id: str) -> dict | None:
    raw = _redis().get(_draft_key(draft_id))
    return json.loads(raw) if raw else None


def _save(record: dict) -> None:
    client = _redis()
    draft_id = record["draft_id"]
    username = record["username"]
    ttl = settings.DRAFT_TTL_SEC
    client.setex(_draft_key(draft_id), ttl, json.dumps(record, ensure_ascii=False))
    client.zadd(_user_drafts_key(username), {draft_id: record["updated_at"]})
    client.expire(_user_drafts_key(username), ttl)


def _delete_files(username: str, draft_id: str) -> None:
    path = draft_dir(username, draft_id)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def _image_path(username: str, draft_id: str, image_id: str, filename: str) -> Path:
    suffix = Path(filename).suffix.lower()
    if not suffix or len(suffix) > 8:
        suffix = mimetypes.guess_extension("image/jpeg") or ".jpg"
    return draft_dir(username, draft_id) / f"{image_id}{suffix}"


def list_drafts_for_session(session: dict, draft_type: str | None = None) -> list[dict]:
    """사용자 임시저장 목록을 반환한다. draft_type을 주면 해당 종류만 거른다."""
    username = session["username"]
    client = _redis()
    draft_ids = client.zrevrange(_user_drafts_key(username), 0, settings.DRAFT_MAX_PER_USER - 1)
    items: list[dict] = []
    for draft_id in draft_ids:
        draft = _load(draft_id)
        if not draft or not can_access_draft(session, draft):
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
    base = draft_list_item(draft)
    base.update(
        {
            "template_custom": draft.get("template_custom", ""),
            "text": draft.get("text", ""),
            "instruction": draft.get("instruction", ""),
            "images": draft.get("images") or [],
        }
    )
    return base


def get_draft_for_session(session: dict, draft_id: str) -> dict | None:
    draft = _load(draft_id)
    if not draft or not can_access_draft(session, draft):
        return None
    return draft


def get_image_file(session: dict, draft_id: str, image_id: str) -> tuple[Path, str] | None:
    draft = get_draft_for_session(session, draft_id)
    if not draft:
        return None
    for image in draft.get("images") or []:
        if image.get("image_id") != image_id:
            continue
        path = _image_path(
            draft["username"], draft_id, image_id, image.get("filename", "image.jpg")
        )
        if not path.exists():
            return None
        return path, image.get("mime") or "application/octet-stream"
    return None


def _write_images(
    username: str,
    draft_id: str,
    *,
    ai_images: list[dict],
    representative_image: dict | None,
) -> list[dict]:
    out: list[dict] = []
    target = draft_dir(username, draft_id)
    target.mkdir(parents=True, exist_ok=True)

    for image in ai_images:
        image_id = secrets.token_urlsafe(10)
        filename = image.get("filename") or "image.jpg"
        path = _image_path(username, draft_id, image_id, filename)
        path.write_bytes(image["content"])
        out.append(
            {
                "image_id": image_id,
                "filename": filename,
                "mime": image.get("mime") or "application/octet-stream",
                "role": "ai",
                "size": len(image["content"]),
            }
        )

    if representative_image:
        image_id = secrets.token_urlsafe(10)
        filename = representative_image.get("filename") or "representative.jpg"
        path = _image_path(username, draft_id, image_id, filename)
        path.write_bytes(representative_image["content"])
        out.append(
            {
                "image_id": image_id,
                "filename": filename,
                "mime": representative_image.get("mime") or "application/octet-stream",
                "role": "representative",
                "size": len(representative_image["content"]),
            }
        )

    return out


def _upsert_draft(
    session: dict,
    *,
    draft_id: str | None,
    draft_type: str,
    fields: dict,
    ai_images: list[dict],
    representative_image: dict | None,
) -> dict:
    """종류(generate/append)별 임시저장을 생성하거나 갱신하는 공통 경로."""
    username = session["username"]
    client = _redis()
    now = _now()

    if draft_id:
        existing = get_draft_for_session(session, draft_id)
        if not existing:
            raise LookupError("draft_not_found")
        _delete_files(username, draft_id)
        record = existing
        record.update(fields)
        record["draft_type"] = draft_type
        record["updated_at"] = now
    else:
        count = client.zcard(_user_drafts_key(username))
        if count >= settings.DRAFT_MAX_PER_USER:
            raise ValueError("draft_limit_reached")
        draft_id = secrets.token_urlsafe(12)
        record = {
            "draft_id": draft_id,
            "username": username,
            "draft_type": draft_type,
            "images": [],
            "created_at": now,
            "updated_at": now,
            **fields,
        }

    record["images"] = _write_images(
        username,
        draft_id,
        ai_images=ai_images,
        representative_image=representative_image,
    )
    _save(record)
    return draft_detail(record)


def save_generate_draft(
    session: dict,
    *,
    draft_id: str | None,
    template_name: str,
    template_custom: str,
    page_title: str,
    text: str,
    label: str,
    ai_images: list[dict],
    representative_image: dict | None,
) -> dict:
    return _upsert_draft(
        session,
        draft_id=draft_id,
        draft_type=DRAFT_TYPE_GENERATE,
        fields={
            "template_name": template_name,
            "template_custom": template_custom,
            "page_title": page_title,
            "text": text,
            "label": label or page_title or "제목 없음",
        },
        ai_images=ai_images,
        representative_image=representative_image,
    )


def save_append_draft(
    session: dict,
    *,
    draft_id: str | None,
    page_title: str,
    text: str,
    instruction: str,
    label: str,
    ai_images: list[dict],
    representative_image: dict | None,
) -> dict:
    """기존 문서 수정(append) 폼을 임시저장한다. 생성 초안과 별개로 관리된다."""
    return _upsert_draft(
        session,
        draft_id=draft_id,
        draft_type=DRAFT_TYPE_APPEND,
        fields={
            "page_title": page_title,
            "text": text,
            "instruction": instruction,
            "label": label or page_title or "제목 없음",
        },
        ai_images=ai_images,
        representative_image=representative_image,
    )


def delete_draft(session: dict, draft_id: str) -> bool:
    draft = get_draft_for_session(session, draft_id)
    if not draft:
        return False
    username = draft["username"]
    client = _redis()
    client.delete(_draft_key(draft_id))
    client.zrem(_user_drafts_key(username), draft_id)
    _delete_files(username, draft_id)
    return True
