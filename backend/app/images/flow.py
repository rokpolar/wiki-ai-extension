"""Image checks and post-upload verification. The MCP host handles photo write confirmation."""

from __future__ import annotations

from mcp.shared.exceptions import MCPError, NoBackChannelError

from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.integrations.mediawiki.uploads import upload_representative_image

# Errors when no confirmation round-trip exists: sessionless calls or context outside a request.
_ELICIT_FAILURES = (MCPError, NoBackChannelError, TimeoutError, ValueError, RuntimeError)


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
