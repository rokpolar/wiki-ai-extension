"""Compare a MediaWiki preview with the infobox it should show. Findings are warnings only."""

import html
import re

from app.products.projection import PARAMETER

_HIDDEN = {PARAMETER, "사진", "문서 상태", "SKU 사양"}
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_MARKUP = ("[[", "{{", "<", "'''", "http")


def _flat(text):
    return _SPACE.sub("", html.unescape(text)).casefold()


def _plain_values(params):
    return {
        name: value
        for name, value in params.items()
        if name not in _HIDDEN and value and not any(mark in value for mark in _MARKUP)
    }


def check(preview, params):
    """Return status and problems. An empty preview was not checked, so it proves nothing."""
    rendered = (preview or {}).get("rendered_html") or ""
    parse_warnings = [str(item) for item in (preview or {}).get("parse_warnings") or []]
    if not rendered:
        return {"status": "not_checked", "parse_warnings": parse_warnings, "missing_values": []}
    page = _flat(_TAG.sub(" ", rendered))
    missing = sorted(
        name for name, value in _plain_values(params).items() if _flat(value) not in page
    )
    return {
        "status": "warnings" if missing or parse_warnings else "ok",
        "parse_warnings": parse_warnings,
        "missing_values": missing,
    }


def check_boxes(preview, boxes):
    """check() for a page with one infobox per hardware revision. `boxes` is each infobox's
    (revision label, parameters); a missing value names the revision it is missing from.
    """
    results = [(label, check(preview, params)) for label, params in boxes]
    first = results[0][1]
    missing = sorted(
        f"{name}@{label}" for label, result in results for name in result["missing_values"]
    )
    if first["status"] == "not_checked":
        return first
    return {
        "status": "warnings" if missing or first["parse_warnings"] else "ok",
        "parse_warnings": first["parse_warnings"],
        "missing_values": missing,
    }
