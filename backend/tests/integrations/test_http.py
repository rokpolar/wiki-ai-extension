"""외부 HTTP 공통 계층 테스트 — SSRF 차단, 리다이렉트 재검증, 크기 제한."""

import pytest

from app.integrations import http
from app.integrations.http import FetchError, fetch, validate_public_url


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None, url=""):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.url = url
        self.closed = False

    def iter_content(self, chunk_size):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start : start + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    def get(self, url, **kwargs):
        assert kwargs["allow_redirects"] is False
        assert kwargs["stream"] is True
        self.urls.append(url)
        response = self.responses.pop(0)
        response.url = response.url or url
        return response


@pytest.fixture
def dns(monkeypatch):
    table = {}
    monkeypatch.setattr(http, "resolve_host", lambda host: table.get(host, ["93.184.216.34"]))
    return table


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.17.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "::1",
        "fd00::1",
        "::ffff:127.0.0.1",
    ],
)
def test_private_addresses_are_blocked(dns, address):
    dns["internal.example"] = [address]
    with pytest.raises(FetchError) as exc_info:
        validate_public_url("http://internal.example/")
    assert exc_info.value.code == "URL_NOT_ALLOWED"


def test_mixed_public_and_private_resolution_is_blocked(dns):
    dns["rebind.example"] = ["93.184.216.34", "10.0.0.1"]
    with pytest.raises(FetchError):
        validate_public_url("https://rebind.example/")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/", "http:///nohost"])
def test_non_http_urls_are_blocked(url):
    with pytest.raises(FetchError) as exc_info:
        validate_public_url(url)
    assert exc_info.value.code == "URL_NOT_ALLOWED"


def test_redirect_to_private_address_is_blocked(dns):
    dns["evil.example"] = ["127.0.0.1"]
    session = FakeSession([FakeResponse(302, headers={"Location": "http://evil.example/admin"})])
    with pytest.raises(FetchError) as exc_info:
        fetch("https://public.example/start", session=session)
    assert exc_info.value.code == "URL_NOT_ALLOWED"
    assert session.urls == ["https://public.example/start"]


def test_relative_redirect_is_followed(dns):
    session = FakeSession(
        [FakeResponse(301, headers={"Location": "/next"}), FakeResponse(200, b"ok")]
    )
    result = fetch("https://public.example/a", session=session)
    assert session.urls == ["https://public.example/a", "https://public.example/next"]
    assert result.content == b"ok"


def test_too_many_redirects(dns):
    loops = [
        FakeResponse(302, headers={"Location": "/loop"}) for _ in range(http.MAX_REDIRECTS + 1)
    ]
    with pytest.raises(FetchError) as exc_info:
        fetch("https://public.example/loop", session=FakeSession(loops))
    assert exc_info.value.code == "TOO_MANY_REDIRECTS"


def test_response_size_limit_streaming(dns):
    response = FakeResponse(200, b"x" * 200_000)
    with pytest.raises(FetchError) as exc_info:
        fetch("https://public.example/big", session=FakeSession([response]), max_bytes=100_000)
    assert exc_info.value.code == "RESPONSE_TOO_LARGE"
    assert response.closed


def test_response_size_limit_content_length(dns):
    response = FakeResponse(200, b"", headers={"Content-Length": "999999999"})
    with pytest.raises(FetchError):
        fetch("https://public.example/big", session=FakeSession([response]), max_bytes=1000)


def test_text_uses_declared_charset(dns):
    body = "한글".encode("euc-kr")
    response = FakeResponse(200, body, headers={"Content-Type": "text/html; charset=euc-kr"})
    assert fetch("https://public.example/", session=FakeSession([response])).text == "한글"


# ─── DNS rebinding — 연결 시점 IP 고정 ─────────────────────────────────────


def _pinned_connection(host: str, *, https: bool = False):
    cls = http._PinnedHTTPSConnection if https else http._PinnedHTTPConnection
    return cls(host, 443 if https else 80, timeout=3)


def test_connect_time_rebinding_to_private_address_is_blocked(monkeypatch):
    # 사전 검증 뒤 DNS가 내부 주소로 바뀌어도 소켓을 열기 전에 다시 검증해 막는다
    monkeypatch.setattr(http, "resolve_host", lambda host: ["127.0.0.1"])
    opened = []
    monkeypatch.setattr(
        http.urllib3_connection, "create_connection", lambda *a, **kw: opened.append(a)
    )
    with pytest.raises(FetchError) as exc_info:
        _pinned_connection("rebind.example")._new_conn()
    assert exc_info.value.code == "URL_NOT_ALLOWED"
    assert opened == []


def test_connection_uses_validated_ip_and_keeps_hostname_for_tls(monkeypatch):
    monkeypatch.setattr(http, "resolve_host", lambda host: ["93.184.216.34"])
    opened = []

    def fake_create_connection(address, *args, **kwargs):
        opened.append(address)
        return object()

    monkeypatch.setattr(http.urllib3_connection, "create_connection", fake_create_connection)
    conn = _pinned_connection("public.example", https=True)
    conn._new_conn()
    assert opened == [("93.184.216.34", 443)]
    # Host 헤더, SNI, 인증서 검증에 쓰는 이름은 원래 호스트 이름 그대로다
    assert conn.host == "public.example"


def test_public_session_ignores_env_proxies_and_refuses_proxy_use(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://10.0.0.1:3128")
    session = http.build_public_session()
    assert session.trust_env is False
    assert session.proxies == {}
    adapter = session.get_adapter("https://public.example/")
    assert isinstance(adapter, http.PublicHTTPAdapter)
    with pytest.raises(FetchError):
        adapter.proxy_manager_for("http://10.0.0.1:3128")


def test_fetch_pins_caller_supplied_sessions(dns):
    session = http.build_session()
    with pytest.raises(RuntimeError, match="실제 네트워크"):
        fetch("https://public.example/", session=session)
    assert isinstance(session.get_adapter("https://public.example/"), http.PublicHTTPAdapter)
    assert session.trust_env is False


class ClosingSession(FakeSession):
    closed = False

    def close(self):
        self.closed = True


@pytest.mark.parametrize("fails", [False, True])
def test_fetch_closes_only_the_session_it_created(dns, monkeypatch, fails):
    def session():
        return ClosingSession([FakeResponse(body=b"x" * 10)])

    owned, supplied = session(), session()
    monkeypatch.setattr(http, "build_public_session", lambda: owned)
    for given in (None, supplied):
        if fails:
            with pytest.raises(FetchError, match="넘습니다"):
                fetch("https://example.com/", session=given, max_bytes=1)
        else:
            assert fetch("https://example.com/", session=given).content == b"x" * 10
    assert owned.closed and not supplied.closed
