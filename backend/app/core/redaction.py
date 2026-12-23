"""Redact passwords, tokens and cookies before diagnostic logging. Never retain password
values. Replace client secrets, authorization codes, access/refresh tokens and transactions
with the first 12 SHA-256 characters and length, so prefixes can be compared with Redis
token digests. Free text and raw bodies cannot be attributed to one field, so secrets found
there are replaced outright.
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
# Every bearer value issued by this server or Build Studio carries one of these prefixes. The
# match also covers tokens cut short by body truncation.
_TOKEN_RE = re.compile(r"sff_(?:at|rt|code|pat|upl)_[A-Za-z0-9_-]+")
# Fields whose values must never be retained.
PASSWORD_FIELDS = frozenset({"password"})
# Fields represented by a SHA-256 prefix (12 characters) and length.
SECRET_FIELDS = frozenset(
    {
        "access_token",
        "assertion",
        "authorization",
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
        "secret",
        "token",
        "transaction",
        "wiki_cookies",
        "wiki_session_id",
    }
)

_SECRET_KEYS_PATTERN = "|".join(sorted(re.escape(k) for k in PASSWORD_FIELDS | SECRET_FIELDS))
# A secret JSON field up to its opening value quote. Tool results carry JSON inside JSON strings,
# so quotes may be preceded by backslashes; group 2 captures them to identify the nesting level.
_JSON_SECRET_RE = re.compile(
    rf'''("(?:{_SECRET_KEYS_PATTERN})\\*+"(?:\s|\\+[nrt])*:(?:\s|\\+[nrt])*)(\\*+)"''',
    re.IGNORECASE,
)
_QUOTE_RE = re.compile(r'(?<!\\)(\\*+)"')
# Stop at a quote only where it closes a JSON string, so a URL inside JSON does not swallow the
# fields after it while a stray quote inside a form value stays redacted.
_FORM_SECRET_RE = re.compile(
    rf"""(^|[?&])((?:{_SECRET_KEYS_PATTERN})=)"""
    r"""[^&\s]*?(?=[&\s]|$|(?<!\\)\\*+"(?:\s|\\+[nrt])*(?:[,}\]]|$))""",
    re.IGNORECASE,
)
# Host-provided location/browser context is unused for diagnostics; do not retain its values.
HOST_METADATA_FIELD = "_meta"
_HOST_METADATA_RE = re.compile(r'("_meta"\s*:\s*)\{(?:[^{}]|\{[^{}]*(?:\}|$))*(?:\}|$)')


def fingerprint(value: str) -> str:
    digest = sha256_text(value)[:12]
    return f"[sha256:{digest} len={len(value)}]"


def redact_tokens(text: str) -> str:
    """Redact prefixed tokens only; safe to run over already masked or serialized output."""
    return _TOKEN_RE.sub(REDACTED, text)


def _mask_key(key: Any) -> Any:
    return redact_tokens(key) if isinstance(key, str) else key


def mask(value: Any, key: str | None = None) -> Any:
    """Redact secrets by key name and inside other strings; retain numbers such as JSON-RPC
    error codes. Secret keys are fingerprinted from the original value, before text redaction.
    """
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
            return {_mask_key(str(k)): REDACTED for k in value}
        if isinstance(value, list):
            return [mask(item, key) for item in value]
        return value
    if isinstance(value, dict):
        return {_mask_key(k): mask(v, k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [mask(item, key) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def _secret_value_end(text: str, start: int, level: int) -> int:
    """Return where a JSON string value opened by `level` backslashes and a quote ends.

    One nesting level turns n backslashes before a quote into 2n+1, and a literal backslash in
    the value into 2n+2. A quote belonging to an outer string means the inner JSON was cut off;
    leave that quote in place. Without any closing quote the value runs to the end of the text.
    """
    while quote := _QUOTE_RE.search(text, start):
        remainder = len(quote[1]) % (2 * level + 2)
        if remainder == level:
            return quote.end()
        if remainder != 2 * level + 1:
            return quote.start()
        start = quote.end()
    return len(text)


def _redact_json_secrets(text: str) -> str:
    out: list[str] = []
    position = 0
    while field := _JSON_SECRET_RE.search(text, position):
        quote = field[2] + '"'
        out += [text[position : field.start()], field[1], quote, REDACTED, quote]
        position = _secret_value_end(text, field.end(), len(field[2]))
    return "".join([*out, text[position:]])


def redact_text(text: str) -> str:
    """Redact tokens and secret fields in free text and truncated or unparseable bodies."""
    text = _TEMP_FILE_URL_RE.sub(REDACTED, text)
    text = _HOST_METADATA_RE.sub(rf'\1"{REDACTED}"', text)
    text = _redact_json_secrets(text)
    text = _FORM_SECRET_RE.sub(rf"\1\2{REDACTED}", text)
    return redact_tokens(text)


def masked_pairs(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Redact query/form pairs into a dictionary; collect repeated keys into lists."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        masked = mask(value, key)
        key = redact_tokens(key)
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
    return redact_tokens(
        urlunsplit(
            parts._replace(
                netloc=netloc,
                path=redact_text(parts.path),
                query=urlencode(masked, safe="[]:= "),
                fragment=fragment,
            )
        )
    )


def masked_authorization(value: str) -> dict[str, Any]:
    """Return the authorization scheme and fingerprint; keep only client_id readable for Basic."""
    scheme, _, credential = value.strip().partition(" ")
    credential = credential.strip()
    if not credential and scheme.lower() not in {"", "basic", "bearer"}:
        # A client sent the bare credential without a scheme.
        return {"scheme": "", "credential": fingerprint(scheme)}
    info: dict[str, Any] = {"scheme": redact_tokens(scheme)}
    if not credential:
        return info
    if scheme.lower() == "basic":
        # client_secret_basic: retain client_id, but only a fingerprint of the secret.
        try:
            client_id, _, secret = base64.b64decode(credential).decode("utf-8").partition(":")
            info["client_id"] = redact_tokens(client_id)
            info["client_secret"] = fingerprint(secret)
            return info
        except (ValueError, UnicodeDecodeError):
            pass
    info["credential"] = fingerprint(credential)
    return info
