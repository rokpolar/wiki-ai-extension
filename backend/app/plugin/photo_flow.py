"""이미지 검사와 업로드 후 확인. 사진 write confirmation은 MCP host가 담당한다."""

from __future__ import annotations

import secrets
from typing import Literal

from mcp.server.mcpserver.context import Context
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel, Field

from app.core.config import settings
from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.integrations.mediawiki.uploads import upload_representative_image
from app.plugin import store
from app.plugin.files import ImageRejected, download_chatgpt_image
from app.plugin.request_log import note

# 확인 창 왕복 채널이 없을 때(무세션 호출, 요청 밖 Context) 나는 예외
_ELICIT_FAILURES = (MCPError, ValueError, RuntimeError)
ALLOWED = frozenset({"allow", "preapproved"})


class PreapprovalConsent(BaseModel):
    """예약 작업용 사전 승인을 만들지 고른다."""

    decision: Literal["create", "cancel"] = Field(description="create는 사전 승인을 만듭니다.")


def decision(value: str, *, error_code: str | None = None, **extra) -> dict:
    return {"decision": value, "error_code": error_code, **extra}


async def ask_photo_approval(
    ctx: Context | None, *, owner: str, count: int, placement: str
) -> dict:
    """호환용: 명시적인 write tool 호출 확인은 host에 맡긴다.

    This helper is called only after OAuth/group/rate-limit checks in write tools.
    It does not attest ownership or grant any server permission.
    """
    return decision("allow" if count > 0 else "skip", correlation_id=None)


def prepare_attachment(file_info: dict) -> tuple[dict | None, dict]:
    """첨부파일 하나를 받아 검사한다. (payload, report)."""
    report = {
        "source": "attachment",
        "file_name": file_info.get("file_name"),
        "status": "candidate",
    }
    try:
        payload = download_chatgpt_image(file_info)
    except ImageRejected as exc:
        return None, {
            **report,
            "status": "failed",
            "error_code": exc.error_code,
            "message": str(exc),
        }
    return payload, {
        **report,
        "status": "validated",
        "error_code": None,
        "mime": payload["mime"],
        "width": payload.get("width"),
        "height": payload.get("height"),
    }


def upload_and_verify(payload: dict, report: dict, **upload_kwargs) -> dict:
    """대표 이미지 하나를 올리고 imageinfo로 확인한다."""
    try:
        uploaded = upload_representative_image(payload, **upload_kwargs)
        if isinstance(uploaded, dict):
            report = {**report, **uploaded}
            name = uploaded.get("filename")
        else:
            name = uploaded
    except WikiPermissionError as exc:
        code = "upload_warning" if "경고" in str(exc) else "upload_denied"
        return {**report, "status": "failed", "error_code": code, "message": str(exc)}
    if not name:
        return {**report, "status": "failed", "error_code": "upload_denied"}
    checked = verify_wiki_file(name)
    if checked["status"] != "verified" or any(
        payload.get(key) is not None and checked.get(key) != payload[key]
        for key in ("mime", "width", "height")
    ):
        return {
            **report,
            "status": "failed",
            "file_status": "failed",
            "error_code": "provenance_write_failed"
            if isinstance(uploaded, dict) and uploaded.get("provenance_status") != "written"
            else "verification_failed",
            "filename": name,
        }
    if isinstance(uploaded, dict) and uploaded.get("provenance_status") != "written":
        return {
            **report,
            **checked,
            "status": "failed",
            "file_status": "verified",
            "error_code": "provenance_write_failed",
        }
    return {**report, **checked, "status": "verified"}


def verify_gallery_reports(reports: list[dict]) -> list[dict]:
    out = []
    for item in reports:
        if not item.get("filename"):
            out.append(item)
            continue
        checked = verify_wiki_file(item["filename"])
        if checked["status"] == "verified":
            out.append({**item, **checked, "upload_status": item["status"], "status": "verified"})
        else:
            out.append({**item, "status": "failed", "error_code": "verification_failed"})
    return out


class PublishConsent(BaseModel):
    """검증된 초안을 위키에 게시할지 고른다."""

    decision: Literal["publish", "cancel"] = Field(
        description="publish는 이 초안을 위키에 저장합니다."
    )


async def ask_publish_approval(ctx: Context | None, *, owner: str, draft: dict) -> dict:
    """게시 허가는 사람의 판단이다. 서버 검증 통과와 따로 받는다.

    새 문서만 사용자가 만든 사전 승인으로 대신할 수 있다. 기존 문서 수정은 항상 확인 창이 필요하다.
    """
    correlation_id = secrets.token_hex(8)
    if ctx is not None:
        try:
            result = await ctx.elicit(
                f"'{draft['page_title']}' 초안을 위키에 게시할까요? "
                f"({'새 문서' if draft['mode'] == 'new' else '기존 문서 수정'}, "
                f"hash {draft['content_hash'][:12]})",
                PublishConsent,
            )
        except _ELICIT_FAILURES as exc:
            note(
                "publish_elicit_failed",
                correlation_id=correlation_id,
                error_type=type(exc).__name__,
            )
        else:
            if result.action == "accept" and result.data.decision == "publish":
                return decision("allow", correlation_id=correlation_id)
            return decision(
                "user_declined", error_code="user_declined", correlation_id=correlation_id
            )
    # 확인 창 없는 게시는 Work 게시 모드에서, 사용자가 만든 새 문서 사전 승인으로만 한다
    if draft["mode"] == "new" and settings.WORK_MODE == "publish":
        approval = store.consume_preapproval(owner, source="publish:new", namespace=0, count=1)
        if approval:
            return decision(
                "preapproved", correlation_id=correlation_id, approval_id=approval["approval_id"]
            )
    return decision(
        "approval_unavailable", error_code="approval_unavailable", correlation_id=correlation_id
    )


async def ask_preapproval(ctx: Context | None, summary: str) -> bool:
    """사전 승인은 사용자가 확인 창에서 직접 고를 때만 만든다."""
    if ctx is None:
        return False
    try:
        result = await ctx.elicit(summary, PreapprovalConsent)
    except _ELICIT_FAILURES:
        return False
    return result.action == "accept" and result.data.decision == "create"
