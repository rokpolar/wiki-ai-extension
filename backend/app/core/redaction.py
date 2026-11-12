"""Redact passwords, tokens and cookies before diagnostic logging. Never retain password
values. Replace client secrets, authorization codes, access/refresh tokens and transactions
with the first 12 SHA-256 characters and length, so prefixes can be compared with Redis
token digests.
"""

from __future__ import annotations

import base64
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.hashing import sha256_text

REDACTED = "[redacted]"
# Temporary file URLs must not leak when nested in a different field or truncated JSON.
_TEMP_FILE_URL_RE = re.compile(
    r"https?://(?:[\w.-]+\.)?(?:oaiusercontent\.com|files\.openai\.com)/[^\s\"<>]*", re.I
)
# Fields whose values must never be retained.
PASSWORD_FIELDS = frozenset({"password"})
# Fields represented by a SHA-256 prefix (12 characters) and length.
SECRET_FIELDS = frozenset(
    {
        "access_token",
        "assertion",
        "client_assertion",
        "client_secret",
        "csrf_token",
        "code",
        "code_verifier",
        "cookies",
        "download_url",
        "id_token",
        "lease_token",
        "lease_token_hash",
        "refresh_token",
        "receipt_token",
        "token",
        "transaction",
        "wiki_cookies",
        "wiki_session_id",
    }
)

_SECRET_KEYS_PATTERN = "|".join(sorted(re.escape(k) for k in PASSWORD_FIELDS | SECRET_FIELDS))
# Prevent leaks from truncated JSON/text, including missing closing quotes.
_JSON_SECRET_RE = re.compile(
    rf'("(?:{_SECRET_KEYS_PATTERN})"\s*:\s*)"(?:[^"\\]|\\.)*(?:"|$)', re.IGNORECASE
)
_FORM_SECRET_RE = re.compile(rf"(^|[?&])((?:{_SECRET_KEYS_PATTERN})=)[^&\s]*", re.IGNORECASE)
# Host-provided location/browser context is unused for diagnostics; do not retain its values.
HOST_METADATA_FIELD = "_meta"
_HOST_METADATA_RE = re.compile(r'("_meta"\s*:\s*)\{(?:[^{}]|\{[^{}]*(?:\}|$))*(?:\}|$)')


def fingerprint(value: str) -> str:
    digest = sha256_text(value)[:12]
    return f"[sha256:{digest} len={len(value)}]"


def mask(value: Any, key: str | None = None) -> Any:
    """Redact secrets by key name; retain numbers such as JSON-RPC error codes."""
    if isinstance(value, str):
        value = _TEMP_FILE_URL_RE.sub(REDACTED, value)
        if (key or "").lower() in {
            "redirect_uri",
            "redirect_uris",
            "resource",
            "url",
            "callback",
            "referer",
            "origin",
            "location",
        }:
            return masked_url(value)
    name = key.lower() if isinstance(key, str) else None
    if name in PASSWORD_FIELDS or name == HOST_METADATA_FIELD:
        return REDACTED
    if name in SECRET_FIELDS:
        if isinstance(value, str):
            return fingerprint(value)
        if isinstance(value, dict):
            return {str(k): REDACTED for k in value}
        if isinstance(value, list):
            return [mask(item, key) for item in value]
        return value
    if isinstance(value, dict):
        return {k: mask(v, k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [mask(item, key) for item in value]
    return value


def redact_text(text: str) -> str:
    """Redact secret fields in truncated or otherwise unparseable bodies."""
    text = _TEMP_FILE_URL_RE.sub(REDACTED, text)
    text = _HOST_METADATA_RE.sub(rf'\1"{REDACTED}"', text)
    text = _JSON_SECRET_RE.sub(rf'\1"{REDACTED}"', text)
    return _FORM_SECRET_RE.sub(rf"\1\2{REDACTED}", text)


def masked_pairs(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Redact query/form pairs into a dictionary; collect repeated keys into lists."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        masked = mask(value, key)
        if key in out:
            existing = out[key]
            out[key] = [*existing, masked] if isinstance(existing, list) else [existing, masked]
        else:
            out[key] = masked
    return out


def masked_query(query: str) -> dict[str, Any] | None:
    if not query:
        return None
    return masked_pairs(parse_qsl(query, keep_blank_values=True))


def masked_url(url: str) -> str:
    """Redact sensitive Location query values such as code and transaction; retain error and
    state.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return redact_text(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    masked = [(k, str(mask(v, k))) for k, v in pairs]
    fragment = redact_text(parts.fragment)
    if "=" in parts.fragment:
        fragment = urlencode(
            [(k, str(mask(v, k))) for k, v in parse_qsl(parts.fragment, keep_blank_values=True)],
            safe="[]:= ",
        )
    netloc = parts.netloc.rsplit("@", 1)[-1] if "@" in parts.netloc else parts.netloc
    return urlunsplit(
        parts._replace(netloc=netloc, query=urlencode(masked, safe="[]:= "), fragment=fragment)
    )


def masked_authorization(value: str) -> dict[str, Any]:
    """Return the authorization scheme and fingerprint; keep only client_id readable for Basic."""
    scheme, _, credential = value.partition(" ")
    info: dict[str, Any] = {"scheme": scheme}
    credential = credential.strip()
    if not credential:
        return info
    if scheme.lower() == "basic":
        # client_secret_basic: retain client_id, but only a fingerprint of the secret.
        try:
            client_id, _, secret = base64.b64decode(credential).decode("utf-8").partition(":")
            info["client_id"] = client_id
            info["client_secret"] = fingerprint(secret)
            return info
        except (ValueError, UnicodeDecodeError):
            pass
    info["credential"] = fingerprint(credential)
    return info
