"""HTTP success is not a usable source: reject empty and bot-block bodies.

Caching, pacing and bounded retries live in ``app.sources.cache``.
"""

from __future__ import annotations

import re

_BLOCK = re.compile(
    r"cf-browser-verification|just a moment|attention required|captcha|보안문자|"
    r"접근이 거부|access denied|enable javascript and cookies",
    re.I,
)


def assess_usable(extracted: dict) -> tuple[bool, str]:
    """Return (usable, reason). reason is usable, empty_body or blocked_page."""
    text = (extracted.get("text") or "").strip()
    rows = [
        row
        for table in extracted.get("tables") or []
        for row in table.get("rows") or []
        if any(str(cell).strip() for cell in row)
    ]
    if _BLOCK.search(text[:4000]) and (len(text) < 2500 or not rows):
        return False, "blocked_page"
    if not text and not rows:
        return False, "empty_body"
    return True, "usable"
