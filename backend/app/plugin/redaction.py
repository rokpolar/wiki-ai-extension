"""진단 로그에 남기기 전에 비밀번호·토큰·쿠키 값을 가린다.

- 비밀번호는 값을 남기지 않는다.
- client_secret·authorization code·access/refresh token·transaction 등은 값 대신
  SHA-256 앞 12자리와 길이만 남긴다. Redis 키(`_digest(token)`)와 앞자리로 대조할 수 있다.
"""

from __future__ import annotations

import base64
import hashlib
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REDACTED = "[redacted]"
# Temporary file URLs must not leak when nested in a different field or truncated JSON.
_TEMP_FILE_URL_RE = re.compile(
    r"https?://(?:[\w.-]+\.)?(?:oaiusercontent\.com|files\.openai\.com)/[^\s\"<>]*", re.I
)
# 값을 전혀 남기지 않는 필드
PASSWORD_FIELDS = frozenset({"password"})
# 값 대신 지문(sha256 앞 12자리 + 길이)을 남기는 필드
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
# 잘린 JSON·텍스트에서도 비밀값이 새지 않게 한다 (닫는 따옴표가 잘려 나간 경우 포함)
_JSON_SECRET_RE = re.compile(
    rf'("(?:{_SECRET_KEYS_PATTERN})"\s*:\s*)"(?:[^"\\]|\\.)*(?:"|$)', re.IGNORECASE
)
_FORM_SECRET_RE = re.compile(rf"(^|[?&])((?:{_SECRET_KEYS_PATTERN})=)[^&\s]*", re.IGNORECASE)
# 호스트가 도구 호출에 붙이는 위치·브라우저 정보. 진단에 쓰지 않으므로 값을 남기지 않는다
HOST_METADATA_FIELD = "_meta"
_HOST_METADATA_RE = re.compile(r'("_meta"\s*:\s*)\{(?:[^{}]|\{[^{}]*(?:\}|$))*(?:\}|$)')


def fingerprint(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"[sha256:{digest} len={len(value)}]"


def mask(value: Any, key: str | None = None) -> Any:
    """키 이름을 보고 비밀값을 지운다. 숫자(JSON-RPC error code 등)는 그대로 둔다."""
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
    """파싱할 수 없는(잘렸거나 형식이 다른) 본문에서 비밀 필드 값을 지운다."""
    text = _TEMP_FILE_URL_RE.sub(REDACTED, text)
    text = _HOST_METADATA_RE.sub(rf'\1"{REDACTED}"', text)
    text = _JSON_SECRET_RE.sub(rf'\1"{REDACTED}"', text)
    return _FORM_SECRET_RE.sub(rf"\1\2{REDACTED}", text)


def masked_pairs(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """쿼리·폼 (키, 값) 목록을 가린 dict로 만든다. 같은 키가 여러 번이면 목록으로 모은다."""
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
    """Location 헤더의 쿼리(code·transaction 등)를 가린다. error·state 등은 그대로 보인다."""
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
    """Authorization 헤더를 방식과 지문으로 바꾼다. Basic이면 client_id만 그대로 보인다."""
    scheme, _, credential = value.partition(" ")
    info: dict[str, Any] = {"scheme": scheme}
    credential = credential.strip()
    if not credential:
        return info
    if scheme.lower() == "basic":
        # client_secret_basic — client_id는 보이고 secret은 지문만 남긴다
        try:
            client_id, _, secret = base64.b64decode(credential).decode("utf-8").partition(":")
            info["client_id"] = client_id
            info["client_secret"] = fingerprint(secret)
            return info
        except (ValueError, UnicodeDecodeError):
            pass
    info["credential"] = fingerprint(credential)
    return info
