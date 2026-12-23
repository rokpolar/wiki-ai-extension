"""Redacted ChatGPT MCP request/response diagnostics in JSONL plus stdout summaries.
Reconstruct discovery, registration, login, token and tool-call stages on the server. Apply
app.core.redaction to passwords/tokens and retain cookie names only. Skip internal loopback
health checks. Application note(event, **fields) calls add decision evidence to the current
request.
"""

from __future__ import annotations

import atexit
import html
import json
import logging
import queue
import re
import threading
import time
import traceback
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.async_io import run_sync
from app.core.config import settings
from app.core.http import client_ip_from
from app.core.redaction import (
    mask,
    masked_authorization,
    masked_pairs,
    masked_query,
    masked_url,
    redact_text,
    redact_tokens,
)
from app.core.request_context import _notes
from app.core.timeutil import utc_iso

logger = logging.getLogger("app.plugin.requests")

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
# Each line holds up to two captured bodies (16 KiB each by default).
WRITER_QUEUE_SIZE = 1000

_HTML_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HTML_ERROR_RE = re.compile(r'<p class="error">(.*?)</p>', re.IGNORECASE | re.DOTALL)


# Body capture.


class _Capture:
    """Capture at most limit body bytes while counting the full body size."""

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
            out["form"] = masked_pairs(parse_qsl(text, keep_blank_values=True))
    elif ctype == "text/html":
        # For our login page, retain only the title and error text.
        title = _HTML_TITLE_RE.search(text)
        error = _HTML_ERROR_RE.search(text)
        if title:
            out["title"] = redact_text(html.unescape(title.group(1).strip()))
        if error:
            out["error"] = redact_text(html.unescape(error.group(1).strip()))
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
    client = scope.get("client")
    return client_ip_from(
        headers.get("x-real-ip", ""), client[0] if client else "unknown", empty_host_unknown=False
    )


def should_skip(scope: Scope, headers: dict[str, str]) -> bool:
    """Skip internal requests such as container health checks that bypass nginx."""
    client = scope.get("client")
    host = client[0] if client else None
    return host in INTERNAL_HOSTS and "x-real-ip" not in headers


# Application notes.


# Recording.


class _JsonlWriter:
    """Append JSONL lines from one background thread, in order, through RotatingFileHandler.

    Disk writes and rotation never run on the event loop. The queue is bounded: when the disk
    cannot keep up, new lines are dropped and counted instead of delaying requests or filling
    memory. Stdout summaries remain in every case, also when the file cannot open.
    """

    def __init__(
        self, path: str, max_bytes: int, backup_count: int, queue_size: int = WRITER_QUEUE_SIZE
    ) -> None:
        self.path = path
        self._handler: RotatingFileHandler | None = None
        self._queue: queue.Queue[str | None] = queue.Queue(queue_size)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._dropped = 0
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
        """Queue one line without waiting for the disk."""
        if self._handler is None:
            return
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="plugin-request-log", daemon=True
                )
                self._thread.start()
                # The interpreter stops daemon threads abruptly; flush first when the server
                # exits without an ASGI shutdown.
                atexit.register(self.close)
            try:
                self._queue.put_nowait(line)
            except queue.Full:
                self._dropped += 1
                if self._dropped == 1:
                    logger.warning("요청 로그 쓰기가 밀려 일부 기록을 건너뜁니다.")
                return
            dropped, self._dropped = self._dropped, 0
        if dropped:
            logger.warning("요청 로그 %d건을 기록하지 못했습니다.", dropped)

    def _run(self) -> None:
        assert self._handler is not None
        while True:
            line = self._queue.get()
            try:
                if line is None:
                    return
                # handle() reports disk errors to stderr itself, so the thread keeps running.
                self._handler.handle(logging.makeLogRecord({"msg": line, "levelno": logging.INFO}))
            finally:
                self._queue.task_done()

    def flush(self) -> None:
        """Wait until every queued line has been written."""
        self._queue.join()

    def close(self) -> None:
        """Write the queued lines, then stop the thread. A later write starts it again."""
        with self._lock:
            thread, self._thread = self._thread, None
            if thread is None:
                return
            self._queue.put(None)
            thread.join()
            assert self._handler is not None
            self._handler.close()
        atexit.unregister(self.close)


class RequestLogMiddleware:
    """Outermost ASGI middleware for redacted HTTP request/response JSONL records."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.max_body = settings.PLUGIN_REQUEST_LOG_MAX_BODY_BYTES
        self.writer = _JsonlWriter(
            settings.PLUGIN_REQUEST_LOG_PATH.strip(),
            settings.PLUGIN_REQUEST_LOG_MAX_FILE_BYTES,
            settings.PLUGIN_REQUEST_LOG_BACKUP_COUNT,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._lifespan(scope, receive, send)
            return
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

        # Authentication can return 401 before reading the body; pre-read small bodies of known size
        # so JSON-RPC method diagnostics remain available, then replay them unchanged to the app.
        replay: list[Message] = []
        length = request_headers.get("content-length", "")
        if (
            scope.get("path") != "/oauth/wiki-login"
            and length.isdigit()
            and 0 < int(length) <= self.max_body
        ):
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
                # Diagnostic log failures must not fail requests.
                logger.exception("요청 로그를 남기지 못했습니다.")

    async def _lifespan(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Flush the log before reporting shutdown as complete; the server may exit right after."""

        async def send_after_flush(message: Message) -> None:
            if message["type"].startswith("lifespan.shutdown."):
                await run_sync(self.writer.close)
            await send(message)

        await self.app(scope, receive, send_after_flush)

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
        for name in ("referer", "origin"):
            if name in req["headers"]:
                req["headers"][name] = masked_url(req["headers"][name])
        if "authorization" in request_headers:
            req["auth"] = masked_authorization(request_headers["authorization"])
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
            res["headers"]["location"] = masked_url(res["headers"]["location"])
        body = _render_body(response_body, response_headers.get("content-type", ""))
        if body:
            res["body"] = body

        record: dict[str, Any] = {
            "ts": utc_iso(timespec="milliseconds"),
            "id": uuid.uuid4().hex[:12],
            "ip": ip,
            "method": method,
            "path": path,
            "query": masked_query(query),
            "status": status,
            "ms": round(elapsed_ms, 1),
            "request": req,
            "response": res,
        }
        if notes:
            record["notes"] = notes
        if error:
            record["error"] = error
        # Paths, user agents and other headers are recorded as sent, so sweep each finished line.
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        self.writer.write(redact_tokens(line))

        summary = f"{method} {path} {status} {elapsed_ms:.0f}ms ip={ip} ua={request_headers.get('user-agent', '-')!r} id={record['id']}"
        if notes:
            summary += " notes=" + json.dumps(notes, ensure_ascii=False)[:SUMMARY_NOTES_MAX_CHARS]
        if error:
            summary += f" error={error['type']}: {error['message'][:200]}"
        logger.log(logging.WARNING if status >= 500 else logging.INFO, redact_tokens(summary))
