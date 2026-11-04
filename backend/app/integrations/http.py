"""외부 HTTP 요청 공통 계층 — User-Agent, 타임아웃, 응답 크기 제한, SSRF 방어.

외부(사용자·검색 결과·게시글 HTML)에서 온 URL은 반드시 `fetch()`로 가져온다.
- http/https만 허용하고, 호스트가 가리키는 모든 IP가 공인 주소인지 확인한다.
- 소켓은 연결 직전에 다시 해석·검증한 IP로만 연다. 검증과 연결 사이에 DNS 응답이
  바뀌어도(DNS rebinding) 내부 주소로 연결되지 않는다. Host 헤더·TLS SNI·인증서 검증은
  원래 호스트 이름을 그대로 쓴다.
- 환경 변수 프록시는 쓰지 않는다 (프록시가 대신 이름을 해석하면 위 검증이 무의미해진다).
- 리다이렉트는 직접 따라가며 매 단계 URL을 다시 검증한다.
- 본문은 스트리밍으로 읽으며 max_bytes를 넘으면 중단한다.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import requests
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError
from urllib3.util import connection as urllib3_connection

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
    redirects: list[dict] = field(default_factory=list)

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
    """공통 User-Agent를 단 requests 세션을 만든다.

    위키 API처럼 설정으로 정해진 신뢰 호스트 전용이다. 외부 URL은 `build_public_session()`을 쓴다.
    """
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


def public_addresses(host: str) -> list[str]:
    """호스트를 해석해 IP 목록을 반환한다. 하나라도 공인 주소가 아니면 FetchError."""
    try:
        addresses = resolve_host(host)
    except (OSError, UnicodeError) as exc:
        raise FetchError("FETCH_FAILED", f"호스트를 찾을 수 없습니다: {host}") from exc
    try:
        public = bool(addresses) and all(_is_public_ip(addr) for addr in addresses)
    except ValueError:
        public = False
    if not public:
        raise FetchError("URL_NOT_ALLOWED", f"내부·사설 네트워크 주소는 요청할 수 없습니다: {host}")
    return addresses


def validate_public_url(url: str) -> None:
    """외부 요청을 보내도 되는 공인 http(s) URL인지 확인한다. 아니면 FetchError."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError("URL_NOT_ALLOWED", f"http/https URL만 허용됩니다: {url}")
    try:
        public_addresses(parsed.hostname)
    except FetchError as exc:
        if exc.code == "URL_NOT_ALLOWED":
            raise FetchError(
                "URL_NOT_ALLOWED", f"내부·사설 네트워크 주소는 요청할 수 없습니다: {url}"
            ) from exc
        raise


class _PinnedConnectionMixin:
    """소켓을 열기 직전에 호스트를 다시 해석·검증하고, 검증한 IP로만 연결한다.

    `self.host`(원래 호스트 이름)는 바꾸지 않으므로 Host 헤더·SNI·인증서 호스트 검증은
    그대로 원래 이름으로 이뤄진다. 검증과 연결이 같은 해석 결과를 쓰므로 DNS rebinding으로
    내부 주소에 연결될 수 없다.
    """

    def _new_conn(self) -> socket.socket:
        host = self._dns_host.rstrip(".").strip("[]")
        addresses = public_addresses(host)
        last_error: OSError | None = None
        for address in addresses:
            try:
                sock = urllib3_connection.create_connection(
                    (address, self.port),
                    self.timeout,
                    source_address=self.source_address,
                    socket_options=self.socket_options,
                )
            except OSError as exc:
                last_error = exc
            else:
                return sock
        if isinstance(last_error, TimeoutError):
            raise ConnectTimeoutError(
                self, f"Connection to {self.host} timed out. (connect timeout={self.timeout})"
            ) from last_error
        raise NewConnectionError(
            self, f"Failed to establish a new connection: {last_error}"
        ) from last_error


class _PinnedHTTPConnection(_PinnedConnectionMixin, HTTPConnection):
    pass


class _PinnedHTTPSConnection(_PinnedConnectionMixin, HTTPSConnection):
    pass


class _PinnedHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = _PinnedHTTPConnection


class _PinnedHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = _PinnedHTTPSConnection


class PublicHTTPAdapter(requests.adapters.HTTPAdapter):
    """연결마다 목적지 IP를 공인 주소로 검증·고정하는 어댑터. 프록시는 허용하지 않는다."""

    def init_poolmanager(self, *args, **kwargs) -> None:
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            "http": _PinnedHTTPConnectionPool,
            "https": _PinnedHTTPSConnectionPool,
        }

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        raise FetchError("URL_NOT_ALLOWED", "외부 URL 요청에는 프록시를 쓸 수 없습니다.")


def _harden_session(session: requests.Session) -> requests.Session:
    """외부 URL용으로 세션에 IP 고정 어댑터를 달고 환경 변수 프록시를 끈다."""
    if not getattr(session, "_public_pinned", False):
        adapter = PublicHTTPAdapter()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session.trust_env = False
        session.proxies = {}
        session._public_pinned = True
    return session


def build_public_session(headers: dict[str, str] | None = None) -> requests.Session:
    """외부(사용자 제공) URL 전용 세션 — 연결 시점 IP 검증·고정, 프록시 없음."""
    return _harden_session(build_session(headers))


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
    호출부가 넘긴 requests 세션에도 IP 고정 어댑터를 달아, 어떤 경로로도 검증을 우회하지 못하게 한다.
    """
    if session is None:
        session = build_public_session()
    elif isinstance(session, requests.Session):
        _harden_session(session)
    timeout = timeout or settings.HTTP_FETCH_TIMEOUT
    max_bytes = max_bytes or settings.HTTP_MAX_RESPONSE_BYTES

    current = url
    redirects = []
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
                target = urljoin(current, location)
                redirects.append({"url": current, "status": response.status_code, "target": target})
                current = target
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
                redirects=redirects,
            )
        finally:
            response.close()

    raise FetchError("TOO_MANY_REDIRECTS", f"리다이렉트가 {MAX_REDIRECTS}회를 넘었습니다: {url}")
