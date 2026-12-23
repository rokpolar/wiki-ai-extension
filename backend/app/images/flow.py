"""Image checks and post-upload verification. The MCP host handles photo write confirmation."""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, TypeVar

from mcp.shared.exceptions import MCPError, NoBackChannelError

from app.images.prefetch import prefetch
from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.fileinfo import verify_wiki_file, verify_wiki_files
from app.integrations.mediawiki.uploads import UserSites, upload_representative_image
from app.wikitext.image_check import exif_swaps_axes

# Errors when no confirmation round-trip exists: sessionless calls or context outside a request.
_ELICIT_FAILURES = (MCPError, NoBackChannelError, TimeoutError, ValueError, RuntimeError)

T = TypeVar("T")


@dataclass(frozen=True)
class PreparedImage:
    """A checked download ready to upload."""

    payload: dict
    report: dict
    provenance: dict


@dataclass(frozen=True)
class _Expected:
    """What the wiki must report for the uploaded bytes."""

    mime: str | None
    width: int | None
    height: int | None
    swaps_axes: bool

    @classmethod
    def of(cls, payload: dict) -> _Expected:
        width, height = payload.get("width"), payload.get("height")
        swaps = (
            width is not None
            and height is not None
            and width != height
            and exif_swaps_axes(base64.b64decode(payload.get("base64") or ""))
        )
        return cls(payload.get("mime"), width, height, swaps)

    def matches(self, checked: dict) -> bool:
        if self.mime is not None and checked.get("mime") != self.mime:
            return False
        width, height = checked.get("width"), checked.get("height")
        if self.swaps_axes and (width, height) == (self.height, self.width):
            # $wgEnableAutoRotation reports a photo stored sideways by its displayed size.
            return True
        return self.width in (None, width) and self.height in (None, height)


@dataclass(frozen=True)
class _Stored:
    """A file the wiki accepted but that imageinfo has not confirmed yet."""

    expected: _Expected
    report: dict
    uploaded: Any
    name: str


def _store(payload: dict, report: dict, **upload_kwargs) -> _Stored | dict:
    """Upload one image. Returns a failure report when the wiki did not take it."""
    expected = _Expected.of(payload)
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
    return _Stored(expected, report, uploaded, name)


def _confirm(stored: _Stored, checked: dict) -> dict:
    """Combine the upload with its imageinfo; the file and its provenance fail separately."""
    unrecorded = (
        isinstance(stored.uploaded, dict) and stored.uploaded.get("provenance_status") != "written"
    )
    if checked["status"] != "verified" or not stored.expected.matches(checked):
        return {
            **stored.report,
            "status": "failed",
            "file_status": "failed",
            "error_code": "provenance_write_failed" if unrecorded else "verification_failed",
            "filename": stored.name,
        }
    if unrecorded:
        return {
            **stored.report,
            **checked,
            "status": "failed",
            "file_status": "verified",
            "error_code": "provenance_write_failed",
        }
    return {**stored.report, **checked, "status": "verified"}


def upload_and_verify(payload: dict, report: dict, **upload_kwargs) -> dict:
    """Upload one representative image and verify it through imageinfo."""
    stored = _store(payload, report, **upload_kwargs)
    if isinstance(stored, dict):
        return stored
    return _confirm(stored, verify_wiki_file(stored.name))


def upload_batch(
    items: Iterable[T],
    prepare: Callable[[T], PreparedImage | dict],
    *,
    wiki_cookies: dict | None,
    **upload_kwargs,
) -> list[dict | Exception]:
    """Upload several images for one user; one outcome per item, in order.

    prepare downloads one item and may run in parallel; it returns a dict when the item cannot
    be uploaded. Wiki writes stay sequential on one login, and one query verifies all files.
    An item that raised keeps its exception, so the other results are never lost.
    """
    sites = UserSites(wiki_cookies)
    outcomes: list[_Stored | dict | Exception] = []
    for prepared in prefetch(items, prepare):
        if not isinstance(prepared, PreparedImage):
            outcomes.append(prepared)
            continue
        try:
            outcomes.append(
                _store(
                    prepared.payload,
                    prepared.report,
                    provenance=prepared.provenance,
                    wiki_cookies=wiki_cookies,
                    sites=sites,
                    **upload_kwargs,
                )
            )
        except Exception as exc:  # noqa: BLE001 - one failed photo must not lose the rest
            outcomes.append(exc)
    checked = verify_wiki_files([item.name for item in outcomes if isinstance(item, _Stored)])
    return [
        _confirm(item, checked[item.name]) if isinstance(item, _Stored) else item
        for item in outcomes
    ]
