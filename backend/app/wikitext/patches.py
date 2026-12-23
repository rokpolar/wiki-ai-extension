"""Revision-bound section-body edits preserving original text outside requested spans."""

import re
from collections import Counter

import mwparserfromhell
from mwparserfromhell.nodes import Heading

from app.core.errors import AppError
from app.core.hashing import sha256_text as sha

# New sections go before these closing sections.
TAIL_SECTIONS = frozenset({"각주", "같이 보기", "외부 링크", "출처", "참고 문헌", "후기"})
_CATEGORY_LINE = re.compile(r"(?:\[\[\s*(?:분류|category)\s*:[^\[\]]*\]\]\s*)+", re.IGNORECASE)


def heading_key(text: str) -> str:
    cleaned = str(text or "").strip().strip("=").strip()
    return " ".join(mwparserfromhell.parse(cleaned).strip_code().split()).casefold()


def heading_start(text: str, span: dict) -> int:
    return text.rfind("\n", 0, span["body_start"]) + 1


def trailing_block_start(text: str) -> int:
    """Where trailing category links (and blank lines) at the very end of the text begin."""
    lines = text.splitlines(keepends=True)
    index = len(lines)
    while index > 0:
        line = lines[index - 1].strip()
        if not line or _CATEGORY_LINE.fullmatch(line):
            index -= 1
            continue
        break
    return sum(len(line) for line in lines[:index])


def insert_section(text: str, revision_id, heading: str, body: str) -> str:
    """Add a level-2 section before the closing sections (각주, 같이 보기, 외부 링크 …), or
    before the trailing categories when there are none.
    """
    tail = next(
        (
            span
            for span in section_spans(text, revision_id)
            if span["level"] <= 2 and heading_key(span["heading"]) in TAIL_SECTIONS
        ),
        None,
    )
    at = heading_start(text, tail) if tail else trailing_block_start(text)
    head, rest = text[:at].rstrip("\n"), text[at:].lstrip("\n")
    joined = (head + "\n\n" if head else "") + f"== {heading} ==\n{body}\n"
    return joined + ("\n" + rest if rest.strip() else "")


def section_spans(text, revision_id):
    offset = 0
    headings = []
    for node in mwparserfromhell.parse(text).nodes:
        raw = str(node)
        if isinstance(node, Heading):
            headings.append((offset, offset + len(raw), str(node.title).strip(), node.level))
        offset += len(raw)
    counts = Counter(h[2] for h in headings)
    result = []
    for index, (_start, body_start, heading, level) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
        body = text[body_start:end]
        result.append(
            {
                "heading": heading,
                "level": level,
                "preview": " ".join(body.split())[:160],
                "section_id": sha(f"{revision_id}:{index}:{heading}")[:24],
                "body_hash": sha(body),
                "body_start": body_start,
                "body_end": end,
                "duplicate_heading": counts[heading] > 1,
            }
        )
    return result


def apply_section_patches(text, revision_id, patches):
    if not isinstance(patches, list) or not patches:
        raise ValueError("patches must be a non-empty list")
    sections = {s["section_id"]: s for s in section_spans(text, revision_id)}
    replacements = []
    seen = set()
    for patch in patches:
        if not isinstance(patch, dict) or set(patch) != {
            "section_id",
            "expected_body_hash",
            "new_body_wikitext",
        }:
            raise ValueError("patch requires section_id, expected_body_hash, new_body_wikitext")
        section = sections.get(patch["section_id"])
        if not section or section["duplicate_heading"]:
            raise AppError("section_not_unique_or_missing")
        if patch["section_id"] in seen:
            raise AppError("overlapping_patches")
        seen.add(patch["section_id"])
        if section["body_hash"] != patch["expected_body_hash"]:
            raise AppError("section_hash_conflict")
        body = patch["new_body_wikitext"]
        if not isinstance(body, str) or mwparserfromhell.parse(body).filter_headings():
            raise ValueError("patch may replace only section body, not headings")
        replacements.append(
            (section["body_start"], section["body_end"], "\n" + body.strip() + "\n")
        )
    for start, end, body in sorted(replacements, reverse=True):
        text = text[:start] + body + text[end:]
    return text
