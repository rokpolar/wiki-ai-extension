"""Revision-bound section-body edits preserving original text outside requested spans."""

import hashlib
from collections import Counter

import mwparserfromhell
from mwparserfromhell.nodes import Heading


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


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
            raise ValueError("section_not_unique_or_missing")
        if patch["section_id"] in seen:
            raise ValueError("overlapping_patches")
        seen.add(patch["section_id"])
        if section["body_hash"] != patch["expected_body_hash"]:
            raise ValueError("section_hash_conflict")
        body = patch["new_body_wikitext"]
        if not isinstance(body, str) or mwparserfromhell.parse(body).filter_headings():
            raise ValueError("patch may replace only section body, not headings")
        replacements.append(
            (section["body_start"], section["body_end"], "\n" + body.strip() + "\n")
        )
    for start, end, body in sorted(replacements, reverse=True):
        text = text[:start] + body + text[end:]
    return text
