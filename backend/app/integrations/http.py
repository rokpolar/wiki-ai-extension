"""Shared external HTTP requests with User-Agent, timeout, response-size limits and SSRF
protection. Fetch all user/search/post URLs through fetch(). Allow only HTTP(S) hosts whose
resolved addresses are all public. Resolve and validate again immediately before connecting,
then pin the socket to that validated address to prevent DNS rebinding. Preserve the
original Host header, TLS SNI and certificate hostname checks. Disable environment proxies.
Follow redirects explicitly and validate each target. Stream the body and stop at max_bytes.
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

_BOT = "compatible; WikiAIExtensionBot/1.0" + (
    f"; +{settings.plugin_public_url}/ai-extension" if settings.plugin_public_url else ""
)
USER_AGENT = f"Mozilla/5.0 ({_BOT})"
# External sites often refuse agents without the usual browser tokens. This adds them the way
# search crawlers do and still names the service, so a site can recognize and refuse it.
PUBLIC_USER_AGENT = (
    f"Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; {_BOT}) Chrome/143.0.0.0 Safari/537.36"
)
MAX_REDIRECTS = 5
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CHUNK_SIZE = 64 * 1024


class FetchError(Exception):
    """External URL failure; callers use code to select user messages and retry policy."""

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
    """Build a session with the shared User-Agent for configured trusted hosts such as the Wiki
    API. Use build_public_session() for external URLs.
    """
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    if headers:
        session.headers.update(headers)
    return session


def resolve_host(host: str) -> list[str]:
    """Resolve a hostname to IP addresses; replaceable in tests."""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def _is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def public_addresses(host: str) -> list[str]:
    """Resolve a hostname; raise FetchError if any address is not public."""
    try:
        addresses = resolve_host(host)
    except (OSError, UnicodeError) as exc:
        raise FetchError("FETCH_FAILED", f"호스트를 찾을 수 없습니다: {host}") from exc
    try:
        public = bool(addresses) and all(_is_public_ip(addr) for addr in addresses)
    except ValueError:
        public = False
    if not public:
        raise FetchError("URL_NOT_ALLOWED", f"내부/사설 네트워크 주소는 요청할 수 없습니다: {host}")
    return addresses


def validate_public_url(url: str) -> None:
    """Validate a public HTTP(S) URL for external fetching; otherwise raise FetchError."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError("URL_NOT_ALLOWED", f"http/https URL만 허용됩니다: {url}")
    try:
        public_addresses(parsed.hostname)
    except FetchError as exc:
        if exc.code == "URL_NOT_ALLOWED":
            raise FetchError(
                "URL_NOT_ALLOWED", f"내부/사설 네트워크 주소는 요청할 수 없습니다: {url}"
            ) from exc
        raise


class _PinnedConnectionMixin:
    """Resolve and validate immediately before socket creation, then connect only to validated
    IPs. Keep self.host unchanged for Host, SNI and certificate checks. Validation and
    connection use the same resolution result to prevent DNS rebinding into private
    addresses.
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
    """Validate and pin each connection to public destination IPs; reject proxies."""

    def init_poolmanager(self, *args, **kwargs) -> None:
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            "http": _PinnedHTTPConnectionPool,
            "https": _PinnedHTTPSConnectionPool,
        }

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        raise FetchError("URL_NOT_ALLOWED", "외부 URL 요청에는 프록시를 쓸 수 없습니다.")


def _harden_session(session: requests.Session) -> requests.Session:
    """Install the IP-pinning adapter and disable environment proxies for external URLs."""
    if not getattr(session, "_public_pinned", False):
        adapter = PublicHTTPAdapter()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session.trust_env = False
        session.proxies = {}
        session._public_pinned = True
    return session


def build_public_session(headers: dict[str, str] | None = None) -> requests.Session:
    """Build an external-URL session with connection-time IP validation/pinning and no proxies."""
    return _harden_session(build_session({"User-Agent": PUBLIC_USER_AGENT, **(headers or {})}))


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
    """GET an external URL with SSRF checks and a body-size limit. Return HTTP errors as
    FetchResult for callers to interpret. Raise FetchError for network failures, timeouts,
    blocked addresses or excessive size. Harden supplied sessions too, so callers cannot
    bypass IP pinning. Close only a session created here; callers close their own.
    """
    options = {"params": params, "headers": headers, "timeout": timeout, "max_bytes": max_bytes}
    if session is None:
        owned = build_public_session()
        try:
            return _fetch(url, owned, **options)
        finally:
            owned.close()
    if isinstance(session, requests.Session):
        _harden_session(session)
    return _fetch(url, session, **options)


def _fetch(
    url: str,
    session: requests.Session,
    *,
    params: dict | None,
    headers: dict[str, str] | None,
    timeout: float | None,
    max_bytes: int | None,
) -> FetchResult:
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
