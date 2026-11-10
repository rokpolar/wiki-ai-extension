"""디시 HTTP 클라이언트·이미지 URL 검사 테스트."""

import pytest

from app.integrations.dcinside import DcClient, DcFetchError
from app.integrations.dcinside.images import resolve_image_url
from app.integrations.http import FetchResult


@pytest.fixture
def responses(monkeypatch):
    queue: list = []

    def fake_fetch(url, **kwargs):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr("app.integrations.dcinside.client.fetch", fake_fetch)
    return queue


def test_resolve_image_url_only_accepts_dc_hosts():
    assert resolve_image_url("https://dcimg3.dcinside.co.kr/viewimage.php?no=1", None)
    assert resolve_image_url(None, "https://dcimg5.dcinside.com/dccon.php") is not None
    assert resolve_image_url("http://10.0.0.1/viewimage.php?no=1", None) is None
    assert resolve_image_url("https://evil.example/dcimg/viewimage.php", None) is None
    assert resolve_image_url("https://nstatic.dcinside.com/gallview_loading.gif", None) is None


@pytest.mark.parametrize(
    ("status", "code"), [(403, "BLOCKED"), (429, "BLOCKED"), (500, "FETCH_FAILED")]
)
def test_client_maps_http_errors(responses, status, code):
    responses.append(FetchResult(url="u", status=status))
    with pytest.raises(DcFetchError) as exc_info:
        DcClient().get_html("https://gall.dcinside.com/x")
    assert exc_info.value.code == code


def test_client_calls_throttle_before_request(responses):
    calls = []
    responses.append(FetchResult(url="u", status=200, content=b"<html>ok</html>"))
    assert (
        DcClient(throttle=lambda: calls.append(1)).get_html("https://gall.dcinside.com/x")
        == "<html>ok</html>"
    )
    assert calls == [1]
