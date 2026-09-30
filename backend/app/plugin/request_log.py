"""ChatGPT MCP 플러그인 요청·응답 진단 로그.

ChatGPT가 OAuth discovery → 클라이언트 등록 → 로그인 → 토큰 → MCP 호출 중 어디서 멈추는지
서버 쪽에서 재구성할 수 있도록 요청마다 JSON 한 줄(JSONL)을 파일에 남기고 표준 출력에 요약을 찍는다.

- 비밀번호는 남기지 않는다.
- client_secret·authorization code·access/refresh token·transaction 등은 값 대신
  SHA-256 앞 12자리와 길이만 남긴다. Redis 키(`_digest(token)`)와 앞자리로 대조할 수 있다.
- 쿠키는 이름만 남긴다.
- 컨테이너 헬스체크(컨테이너 안 127.0.0.1에서 온 요청)는 기록하지 않는다.

앱 코드는 `note(event, **fields)`로 현재 요청 기록에 판단 근거(예: authorize 거부 사유)를 덧붙인다.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import html
import json
import logging
import re
import time
import traceback
import uuid
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings

logger = logging.getLogger("app.plugin.requests")

REDACTED = "[redacted]"
# 값을 전혀 남기지 않는 필드
PASSWORD_FIELDS = frozenset({"password"})
# 값 대신 지문(sha256 앞 12자리 + 길이)을 남기는 필드
SECRET_FIELDS = frozenset(
    {
        "access_token",
        "assertion",
        "client_assertion",
        "client_secret",
        "code",
        "code_verifier",
        "cookies",
        "download_url",
        "id_token",
        "refresh_token",
        "token",
        "transaction",
        "wiki_cookies",
    }
)

REQUEST_HEADERS = (
    "host",
    "user-agent",
    "accept",
    "content-type",
    "content-length",
    "origin",
    "referer",
    "mcp-protocol-version",
    "mcp-session-id",
    "last-event-id",
    "x-forwarded-for",
    "x-forwarded-proto",
    "cf-ray",
    "cf-ipcountry",
)
RESPONSE_HEADERS = (
    "content-type",
    "content-length",
    "location",
    "www-authenticate",
    "cache-control",
    "mcp-session-id",
    "retry-after",
)
INTERNAL_HOSTS = frozenset({"127.0.0.1", "::1"})
SUMMARY_NOTES_MAX_CHARS = 600

_SECRET_KEYS_PATTERN = "|".join(sorted(re.escape(k) for k in PASSWORD_FIELDS | SECRET_FIELDS))
# 잘린 JSON·텍스트에서도 비밀값이 새지 않게 한다 (닫는 따옴표가 잘려 나간 경우 포함)
_JSON_SECRET_RE = re.compile(
    rf'("(?:{_SECRET_KEYS_PATTERN})"\s*:\s*)"(?:[^"\\]|\\.)*(?:"|$)', re.IGNORECASE
)
_FORM_SECRET_RE = re.compile(rf"(^|[?&])((?:{_SECRET_KEYS_PATTERN})=)[^&\s]*", re.IGNORECASE)
_HTML_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HTML_ERROR_RE = re.compile(r'<p class="error">(.*?)</p>', re.IGNORECASE | re.DOTALL)

_notes: contextvars.ContextVar[list[dict] | None] = contextvars.ContextVar(
    "plugin_request_notes", default=None
)


# ─── 마스킹 ──────────────────────────────────────────────────────────────


def fingerprint(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"[sha256:{digest} len={len(value)}]"


def mask(value: Any, key: str | None = None) -> Any:
    """키 이름을 보고 비밀값을 지운다. 숫자(JSON-RPC error code 등)는 그대로 둔다."""
    name = key.lower() if isinstance(key, str) else None
    if name in PASSWORD_FIELDS:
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
        return [mask(item) for item in value]
    return value


def redact_text(text: str) -> str:
    """파싱할 수 없는(잘렸거나 형식이 다른) 본문에서 비밀 필드 값을 지운다."""
    text = _JSON_SECRET_RE.sub(rf'\1"{REDACTED}"', text)
    return _FORM_SECRET_RE.sub(rf"\1\2{REDACTED}", text)


def _masked_pairs(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        masked = mask(value, key)
        if key in out:
            existing = out[key]
            out[key] = [*existing, masked] if isinstance(existing, list) else [existing, masked]
        else:
            out[key] = masked
    return out


def _masked_query(query: str) -> dict[str, Any] | None:
    if not query:
        return None
    return _masked_pairs(parse_qsl(query, keep_blank_values=True))


def _masked_url(url: str) -> str:
    """Location 헤더의 쿼리(code·transaction 등)를 가린다. error·state 등은 그대로 보인다."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return redact_text(url)
    if not parts.query:
        return url
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    masked = [(k, str(mask(v, k))) for k, v in pairs]
    return urlunsplit(parts._replace(query=urlencode(masked, safe="[]:= ")))


def _authorization(value: str) -> dict[str, Any]:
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


# ─── 본문 캡처 ───────────────────────────────────────────────────────────


class _Capture:
    """ASGI 본문 조각을 limit 바이트까지만 모은다 (전체 크기는 따로 센다)."""

    __slots__ = ("limit", "chunks", "size", "kept")

    def __init__(self, limit: int) -> None:
        self.limit = max(limit, 0)
        self.chunks: list[bytes] = []
        self.size = 0
        self.kept = 0

    def add(self, data: bytes) -> None:
        if not data:
            return
        self.size += len(data)
        room = self.limit - self.kept
        if room > 0:
            piece = data[:room]
            self.chunks.append(piece)
            self.kept += len(piece)

    @property
    def data(self) -> bytes:
        return b"".join(self.chunks)

    @property
    def truncated(self) -> bool:
        return self.size > self.kept


def _render_body(capture: _Capture, content_type: str) -> dict[str, Any] | None:
    if not capture.size:
        return None
    ctype = content_type.split(";", 1)[0].strip().lower()
    out: dict[str, Any] = {"bytes": capture.size}
    if capture.truncated:
        out["truncated"] = True
    raw = capture.data
    text = raw.decode("utf-8", errors="replace")

    if ctype == "application/json" or ctype.endswith("+json"):
        if not capture.truncated:
            try:
                out["json"] = mask(json.loads(raw))
                return out
            except ValueError:
                pass
        out["text"] = redact_text(text)
    elif ctype == "application/x-www-form-urlencoded":
        if capture.truncated:
            out["text"] = redact_text(text)
        else:
            out["form"] = _masked_pairs(parse_qsl(text, keep_blank_values=True))
    elif ctype == "text/html":
        # 우리 로그인 화면이면 제목과 오류 문구만 남긴다
        title = _HTML_TITLE_RE.search(text)
        error = _HTML_ERROR_RE.search(text)
        if title:
            out["title"] = html.unescape(title.group(1).strip())
        if error:
            out["error"] = html.unescape(error.group(1).strip())
    elif ctype.startswith("text/") or not ctype:
        out["text"] = redact_text(text)
    return out


def _header_map(raw_headers: list[tuple[bytes, bytes]]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for name, value in raw_headers:
        key = name.decode("latin-1").lower()
        text = value.decode("latin-1")
        headers[key] = f"{headers[key]}, {text}" if key in headers else text
    return headers


def _client_ip(scope: Scope, headers: dict[str, str]) -> str:
    real_ip = headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    client = scope.get("client")
    return client[0] if client else "unknown"


def should_skip(scope: Scope, headers: dict[str, str]) -> bool:
    """컨테이너 헬스체크처럼 nginx를 거치지 않고 컨테이너 안에서 온 요청은 남기지 않는다."""
    client = scope.get("client")
    host = client[0] if client else None
    return host in INTERNAL_HOSTS and "x-real-ip" not in headers


# ─── 앱 코드용 메모 ───────────────────────────────────────────────────────


def note(event: str, **fields: Any) -> None:
    """현재 요청 기록에 판단 근거를 덧붙인다. 요청 로그 밖에서 부르면 아무 일도 하지 않는다."""
    notes = _notes.get()
    if notes is None:
        return
    notes.append({"event": event, **mask(fields)})


# ─── 기록 ─────────────────────────────────────────────────────────────────


class _JsonlWriter:
    """RotatingFileHandler로 JSONL을 쓴다. 파일을 열 수 없으면 표준 출력 요약만 남긴다."""

    def __init__(self, path: str, max_bytes: int, backup_count: int) -> None:
        self.path = path
        self._handler: RotatingFileHandler | None = None
        if not path:
            return
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
            )
        except OSError as exc:
            logger.warning("요청 로그 파일을 열지 못했습니다 (%s): %s", path, exc)
            return
        handler.setFormatter(logging.Formatter("%(message)s"))
        self._handler = handler

    def write(self, line: str) -> None:
        if self._handler is None:
            return
        self._handler.handle(logging.makeLogRecord({"msg": line, "levelno": logging.INFO}))


class RequestLogMiddleware:
    """모든 HTTP 요청·응답을 마스킹해 JSONL로 남기는 ASGI 미들웨어 (가장 바깥에 둔다)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.max_body = settings.PLUGIN_REQUEST_LOG_MAX_BODY_BYTES
        self.writer = _JsonlWriter(
            settings.PLUGIN_REQUEST_LOG_PATH.strip(),
            settings.PLUGIN_REQUEST_LOG_MAX_FILE_BYTES,
            settings.PLUGIN_REQUEST_LOG_BACKUP_COUNT,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_headers = _header_map(scope.get("headers") or [])
        if should_skip(scope, request_headers):
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        request_body = _Capture(self.max_body)
        response_body = _Capture(self.max_body)
        response: dict[str, Any] = {"status": None, "headers": {}}
        notes: list[dict] = []

        # 인증 미들웨어는 본문을 읽기 전에 401을 돌려준다. 그래도 어떤 JSON-RPC 메서드였는지
        # 남도록, 크기를 아는 작은 본문은 먼저 읽어 두고 앱에 그대로 다시 넘긴다.
        replay: list[Message] = []
        length = request_headers.get("content-length", "")
        if length.isdigit() and 0 < int(length) <= self.max_body:
            while True:
                message = await receive()
                replay.append(message)
                if message["type"] == "http.request":
                    request_body.add(message.get("body", b""))
                if message["type"] != "http.request" or not message.get("more_body"):
                    break
        buffered = bool(replay)

        async def logged_receive() -> Message:
            if replay:
                return replay.pop(0)
            message = await receive()
            if message["type"] == "http.request" and not buffered:
                request_body.add(message.get("body", b""))
            return message

        async def logged_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                response["status"] = message["status"]
                response["headers"] = _header_map(message.get("headers") or [])
            elif message["type"] == "http.response.body":
                response_body.add(message.get("body", b""))
            await send(message)

        error: dict[str, Any] | None = None
        token = _notes.set(notes)
        try:
            await self.app(scope, logged_receive, logged_send)
        except Exception as exc:
            error = {
                "type": type(exc).__name__,
                "message": redact_text(str(exc))[:1000],
                "traceback": redact_text(traceback.format_exc())[-4000:],
            }
            raise
        finally:
            _notes.reset(token)
            try:
                self._emit(
                    scope,
                    request_headers,
                    request_body,
                    response,
                    response_body,
                    notes,
                    error,
                    (time.perf_counter() - started) * 1000,
                )
            except Exception:
                # 진단 로그 때문에 요청이 실패하면 안 된다
                logger.exception("요청 로그를 남기지 못했습니다.")

    def _emit(
        self,
        scope: Scope,
        request_headers: dict[str, str],
        request_body: _Capture,
        response: dict[str, Any],
        response_body: _Capture,
        notes: list[dict],
        error: dict[str, Any] | None,
        elapsed_ms: float,
    ) -> None:
        method = scope.get("method", "")
        path = scope.get("path", "")
        query = (scope.get("query_string") or b"").decode("latin-1")
        status = response["status"] if response["status"] is not None else 500
        ip = _client_ip(scope, request_headers)

        req: dict[str, Any] = {
            "headers": {k: request_headers[k] for k in REQUEST_HEADERS if k in request_headers}
        }
        if "authorization" in request_headers:
            req["auth"] = _authorization(request_headers["authorization"])
        if "cookie" in request_headers:
            req["cookies"] = sorted(
                {part.split("=", 1)[0].strip() for part in request_headers["cookie"].split(";")}
                - {""}
            )
        body = _render_body(request_body, request_headers.get("content-type", ""))
        if body:
            req["body"] = body

        response_headers = response["headers"]
        res: dict[str, Any] = {
            "headers": {k: response_headers[k] for k in RESPONSE_HEADERS if k in response_headers}
        }
        if "location" in res["headers"]:
            res["headers"]["location"] = _masked_url(res["headers"]["location"])
        body = _render_body(response_body, response_headers.get("content-type", ""))
        if body:
            res["body"] = body

        record: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "id": uuid.uuid4().hex[:12],
            "ip": ip,
            "method": method,
            "path": path,
            "query": _masked_query(query),
            "status": status,
            "ms": round(elapsed_ms, 1),
            "request": req,
            "response": res,
        }
        if notes:
            record["notes"] = notes
        if error:
            record["error"] = error
        self.writer.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))

        summary = f"{method} {path} {status} {elapsed_ms:.0f}ms ip={ip} ua={request_headers.get('user-agent', '-')!r} id={record['id']}"
        if notes:
            summary += " notes=" + json.dumps(notes, ensure_ascii=False)[:SUMMARY_NOTES_MAX_CHARS]
        if error:
            summary += f" error={error['type']}: {error['message'][:200]}"
        logger.log(logging.WARNING if status >= 500 else logging.INFO, summary)
