"""Resolve catalog identities without depending on a question template."""

import json
import re
from functools import lru_cache

from sffwiki_rag.index import normalize

SKU_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-/_][A-Za-z0-9]+)*")
SKU_FAMILY_PREFIX = re.compile(r"(.+[-/_])[A-Za-z0-9]+")


def sku_mentions(question):
    return [
        token
        for token in dict.fromkeys(SKU_TOKEN.findall(question))
        if len(token) >= 4 and re.search(r"[A-Za-z]", token) and re.search(r"\d", token)
    ]


def unknown_sku_variant(db, question):
    """Find an unknown token whose exact separator and prefix exist in the index."""
    for token in sku_mentions(question):
        family = SKU_FAMILY_PREFIX.fullmatch(token)
        if not family or len(family[1]) < 5:
            continue
        row = db.execute(
            """
            WITH variants AS (
                SELECT id, UPPER(json_extract(body, '$.sku')) AS sku
                FROM evidence WHERE locator LIKE 'sku/%'
            )
            SELECT e.* FROM variants v JOIN evidence e ON e.id = v.id
            WHERE instr(v.sku, ?) = 1
                AND NOT EXISTS (SELECT 1 FROM variants WHERE sku = ?)
            ORDER BY e.id LIMIT 1
            """,
            (family[1].upper(), token.upper()),
        ).fetchone()
        if row is not None:
            return token, row
    return None


@lru_cache(maxsize=8192)
def name_pattern(name):
    key = normalize(name)
    if len(key) < 3 or re.fullmatch(
        r"(?:\d+(?:mm|cm|g|gb|tb|mhz|mts|rpm|w|l)?|(?:gen|ddr|gddr|lpddr)\d+[a-z]*)", key
    ):
        return None
    if len(key) < 4 and not (re.search(r"[a-z]", key) and re.search(r"\d", key)):
        return None
    words = re.findall(r"[^\W_]+", name)
    if not words:
        return None
    pattern = (
        r"(?<![A-Za-z0-9])" + r"[\W_]*".join(re.escape(word) for word in words) + r"(?![A-Za-z0-9])"
    )
    return re.compile(pattern, re.I)


def name_spans(name, question):
    pattern = name_pattern(name)
    return [match.span() for match in pattern.finditer(question)] if pattern else []


def name_match(name, question):
    return bool(name_spans(name, question))


def resolve_products(db, question, trace=None):
    """Match each mention independently and add exact SKU rows across families."""
    aliases = {}
    suffixes = {}
    for revision, encoded in db.execute("SELECT revision,names FROM catalog"):
        for name in json.loads(encoded):
            aliases.setdefault(normalize(name), {}).setdefault(revision, set()).add(name)
            words = name.split()
            for start in range(1, len(words)):
                form = " ".join(words[start:])
                key = normalize(form)
                if len(key) >= 3 and re.search(r"[a-z]", key) and re.search(r"\d", key):
                    suffixes.setdefault(key, {}).setdefault(revision, set()).add(form)
    # A suffix is an identity only when no other catalog product shares it.
    for key, revisions in suffixes.items():
        for revision, forms in revisions.items():
            aliases.setdefault(key, {}).setdefault(revision, set()).update(forms)
    matches = set()
    ambiguous = set()
    for revisions in aliases.values():
        for revision, forms in revisions.items():
            for form in forms:
                for start, end in name_spans(form, question):
                    if len(revisions) == 1:
                        matches.add((start, end, revision))
                    else:
                        ambiguous.add((start, end, tuple(sorted(revisions))))
    # Suppress a nested model only at the same occurrence. A second, separate
    # occurrence still identifies that model when two related products are compared.
    matches = [
        match
        for match in sorted(matches)
        if not any(
            other[0] <= match[0] and match[1] <= other[1] and other[:2] != match[:2]
            for other in matches
        )
    ]
    ambiguous = {
        item
        for item in ambiguous
        if not any(start <= item[0] and item[1] <= end for start, end, _ in matches)
    }
    named = {revision for _, _, revision in matches}
    tokens = sorted({token.upper() for token in sku_mentions(question)})
    sku_rows = []
    if tokens:
        sku_rows = list(
            db.execute(
                "SELECT * FROM evidence WHERE locator LIKE 'sku/%' "
                "AND UPPER(json_extract(body,'$.sku')) IN ("
                + ",".join("?" for _ in tokens)
                + ") ORDER BY id",
                tokens,
            )
        )
        named.update(row["revision"] for row in sku_rows)
    if trace is not None:
        trace.append(
            {
                "action": "resolve_products",
                "revisions": sorted(named),
                "name_matches": [
                    {"start": start, "end": end, "revision": revision}
                    for start, end, revision in matches
                ],
                "sku_ids": [row["id"] for row in sku_rows],
                "ambiguous_mentions": [
                    {"start": start, "end": end, "revisions": list(revisions)}
                    for start, end, revisions in sorted(ambiguous)
                ],
            }
        )
    return named, sku_rows
