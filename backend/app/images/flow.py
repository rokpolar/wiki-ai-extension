"""Image checks and post-upload verification. The MCP host handles photo write confirmation."""

from __future__ import annotations

from mcp.server.mcpserver.context import Context
from mcp.shared.exceptions import MCPError, NoBackChannelError

from app.images.files import ImageRejected, download_chatgpt_image
from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.integrations.mediawiki.uploads import upload_representative_image

# Errors when no confirmation round-trip exists: sessionless calls or context outside a request.
_ELICIT_FAILURES = (MCPError, NoBackChannelError, TimeoutError, ValueError, RuntimeError)
ALLOWED = frozenset({"allow", "preapproved"})


def decision(value: str, *, error_code: str | None = None, **extra) -> dict:
    return {"decision": value, "error_code": error_code, **extra}


async def ask_photo_approval(
    ctx: Context | None, *, owner: str, count: int, placement: str
) -> dict:
    """Compatibility helper: the host confirms explicit write-tool calls. Call only after
    OAuth, group and rate-limit checks. This does not attest ownership or grant server
    permission.
    """
    return decision("allow" if count > 0 else "skip", correlation_id=None)


def prepare_attachment(file_info: dict) -> tuple[dict | None, dict]:
    """Receive and inspect one attachment; return (payload, report)."""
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
    """Upload one representative image and verify it through imageinfo."""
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
