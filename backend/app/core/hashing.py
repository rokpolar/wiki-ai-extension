"""Stable text and JSON hashes. Compact and spaced formats are distinct contracts."""

import hashlib
import json


def canonical_json(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=True
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def digest(value) -> str:
    return sha256_text(canonical_json(value))


def content_hash(wikitext: str) -> str:
    return sha256_text((wikitext or "").strip())


def spaced_digest(value) -> str:
    return sha256_text(json.dumps(value, ensure_ascii=False, sort_keys=True))
