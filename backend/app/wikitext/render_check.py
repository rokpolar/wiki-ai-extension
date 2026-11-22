"""Compare a MediaWiki preview with the infobox it should show. Findings are warnings only."""

import html
import re

from app.products.projection import PARAMETER
from app.products.reconcile import shown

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


_END = "\x00"  # where a rendered table, the infobox, ends


def _segments(page, boxes):
    """Each infobox's part of the flattened page: from its header (이름 · 버전) to the end of
    its table, or to the next infobox's header. An infobox whose header is not found has no
    part, and prose after the last infobox is no part of it.
    """
    starts, position = [], 0
    for label, params in boxes:
        found = -1
        for header in (f"{params.get('이름', '')} · {label}", label):
            found = page.find(_flat(header), position)
            if found >= 0:
                position = found + 1
                break
        starts.append(found)
    parts = []
    for i, start in enumerate(starts):
        end = next((s for s in starts[i + 1 :] if s > start), len(page))
        table = page.find(_END, start) if start >= 0 else -1
        parts.append(page[start : min(end, table) if table >= 0 else end] if start >= 0 else "")
    return parts


def check_boxes(preview, boxes):
    """check() for a page with one infobox per hardware revision. `boxes` is each infobox's
    (revision label, parameters). Each value is looked for in its own infobox, read as its
    reader sees it, and a missing value names the revision it is missing from.
    """
    first = check(preview, {})
    if first["status"] == "not_checked":
        return first
    html_text = re.sub(r"</table\s*>", _END, preview["rendered_html"], flags=re.IGNORECASE)
    page = _flat(_TAG.sub(" ", html_text))
    missing = sorted(
        f"{name}@{label}"
        for (label, params), part in zip(boxes, _segments(page, boxes), strict=True)
        for name, value in _plain_values({k: shown(v) for k, v in params.items()}).items()
        if _flat(value) not in part
    )
    return {
        "status": "warnings" if missing or first["parse_warnings"] else "ok",
        "parse_warnings": first["parse_warnings"],
        "missing_values": missing,
    }
