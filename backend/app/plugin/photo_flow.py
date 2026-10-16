"""이미지 검사와 업로드 후 확인. 사진 write confirmation은 MCP host가 담당한다."""

from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver.context import Context
from mcp.shared.exceptions import MCPError, NoBackChannelError
from pydantic import BaseModel, Field

from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.integrations.mediawiki.uploads import upload_representative_image
from app.plugin.files import ImageRejected, download_chatgpt_image

# 확인 창 왕복 채널이 없을 때(무세션 호출, 요청 밖 Context) 나는 예외
_ELICIT_FAILURES = (MCPError, NoBackChannelError, TimeoutError, ValueError, RuntimeError)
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


async def ask_preapproval(ctx: Context | None, summary: str) -> bool:
    """사전 승인은 사용자가 확인 창에서 직접 고를 때만 만든다."""
    if ctx is None:
        return False
    try:
        result = await ctx.elicit(summary, PreapprovalConsent)
    except _ELICIT_FAILURES:
        return False
    return result.action == "accept" and result.data.decision == "create"
