"""외부 HTTP 요청 공통 계층 — User-Agent, 타임아웃, 응답 크기 제한, SSRF 방어.

외부(사용자·검색 결과·게시글 HTML)에서 온 URL은 반드시 `fetch()`로 가져온다.
- http/https만 허용하고, 호스트가 가리키는 모든 IP가 공인 주소인지 확인한다.
- 리다이렉트는 직접 따라가며 매 단계 URL을 다시 검증한다.
- 본문은 스트리밍으로 읽으며 max_bytes를 넘으면 중단한다.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import requests

from app.core.config import settings

USER_AGENT = "Mozilla/5.0 (compatible; WikiAIExtensionBot/1.0; +https://sffwiki.org/ai-extension)"
MAX_REDIRECTS = 5
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CHUNK_SIZE = 64 * 1024


class FetchError(Exception):
    """외부 URL 요청 실패. code는 호출부가 사용자 메시지·재시도 판단에 쓴다."""

    def __init__(self, code: str, message: str, *, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass
class FetchResult:
    url: str
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    content: bytes = b""

    @property
    def text(self) -> str:
        charset = "utf-8"
        content_type = self.headers.get("content-type", "")
        if "charset=" in content_type:
            charset = content_type.split("charset=", 1)[1].split(";", 1)[0].strip() or charset
        try:
            return self.content.decode(charset, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


def build_session(headers: dict[str, str] | None = None) -> requests.Session:
    """공통 User-Agent를 단 requests 세션을 만든다."""
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    if headers:
        session.headers.update(headers)
    return session


def resolve_host(host: str) -> list[str]:
    """호스트 이름을 IP 주소 목록으로 해석한다 (테스트에서 교체 가능)."""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def _is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def validate_public_url(url: str) -> None:
    """외부 요청을 보내도 되는 공인 http(s) URL인지 확인한다. 아니면 FetchError."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError("URL_NOT_ALLOWED", f"http/https URL만 허용됩니다: {url}")
    try:
        addresses = resolve_host(parsed.hostname)
    except (OSError, UnicodeError) as exc:
        raise FetchError("FETCH_FAILED", f"호스트를 찾을 수 없습니다: {parsed.hostname}") from exc
    if not addresses or not all(_is_public_ip(addr) for addr in addresses):
        raise FetchError("URL_NOT_ALLOWED", f"내부·사설 네트워크 주소는 요청할 수 없습니다: {url}")


def _read_limited(response: requests.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("Content-Length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise FetchError("RESPONSE_TOO_LARGE", f"응답이 너무 큽니다 ({int(declared):,} bytes).")
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(_CHUNK_SIZE):
        total += len(chunk)
        if total > max_bytes:
            raise FetchError("RESPONSE_TOO_LARGE", f"응답이 {max_bytes:,} bytes를 넘습니다.")
        chunks.append(chunk)
    return b"".join(chunks)


def fetch(
    url: str,
    *,
    session: requests.Session | None = None,
    params: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float | None = None,
    max_bytes: int | None = None,
) -> FetchResult:
    """외부 URL을 SSRF 검증·크기 제한과 함께 GET한다.

    HTTP 오류 상태(4xx/5xx)도 그대로 FetchResult로 돌려주므로 호출부가 상태 코드를 해석한다.
    네트워크 오류·타임아웃·차단된 주소·크기 초과는 FetchError로 올린다.
    """
    session = session or build_session()
    timeout = timeout or settings.HTTP_FETCH_TIMEOUT
    max_bytes = max_bytes or settings.HTTP_MAX_RESPONSE_BYTES

    current = url
    for _ in range(MAX_REDIRECTS + 1):
        validate_public_url(current)
        try:
            response = session.get(
                current,
                params=params,
                headers=headers,
                timeout=timeout,
                allow_redirects=False,
                stream=True,
            )
        except requests.Timeout as exc:
            raise FetchError("FETCH_TIMEOUT", f"요청 시간이 초과되었습니다 ({timeout}s).") from exc
        except requests.RequestException as exc:
            raise FetchError("FETCH_FAILED", f"요청에 실패했습니다: {exc}") from exc

        try:
            location = response.headers.get("Location")
            if response.status_code in _REDIRECT_STATUSES and location:
                current = urljoin(current, location)
                params = None
                continue
            try:
                content = _read_limited(response, max_bytes)
            except requests.RequestException as exc:
                raise FetchError("FETCH_FAILED", f"응답을 읽지 못했습니다: {exc}") from exc
            return FetchResult(
                url=getattr(response, "url", None) or current,
                status=response.status_code,
                headers={k.lower(): v for k, v in response.headers.items()},
                content=content,
            )
        finally:
            response.close()

    raise FetchError("TOO_MANY_REDIRECTS", f"리다이렉트가 {MAX_REDIRECTS}회를 넘었습니다: {url}")
