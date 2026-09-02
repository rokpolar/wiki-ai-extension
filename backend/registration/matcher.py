from __future__ import annotations

import re
import unicodedata


def normalize_wiki_username(value: str) -> str:
    """Normalize text for MediaWiki-compatible, case-insensitive comparison."""
    normalized = unicodedata.normalize("NFKC", value)
    normalized = re.sub(r"[\s_]+", " ", normalized).strip()
    return normalized.casefold()


def has_registration_keyword(title: str) -> bool:
    normalized = unicodedata.normalize("NFKC", title)
    return "가입" in normalized or "신청" in normalized


def _candidate_pattern(username: str) -> re.Pattern[str]:
    words = [re.escape(word) for word in normalize_wiki_username(username).split()]
    inner = r"[\s_]+".join(words)
    # MediaWiki usernames can contain punctuation, so compare token boundaries
    # against letters, numbers, combining marks and underscores.
    return re.compile(rf"(?<![\w]){inner}(?![\w])", re.IGNORECASE)


def match_pending_usernames(body: str, pending_usernames: list[str]) -> list[str]:
    """Return canonical API usernames that occur as complete body tokens."""
    normalized_body = unicodedata.normalize("NFKC", body).casefold()
    matches: list[str] = []
    seen: set[str] = set()
    for canonical in pending_usernames:
        key = normalize_wiki_username(canonical)
        if not key or key in seen:
            continue
        if _candidate_pattern(canonical).search(normalized_body):
            matches.append(canonical)
            seen.add(key)
    return matches


def match_single_pending_username(body: str, pending_usernames: list[str]) -> str | None:
    matches = match_pending_usernames(body, pending_usernames)
    return matches[0] if len(matches) == 1 else None

