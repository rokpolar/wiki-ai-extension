"""디시 HTTP 클라이언트·이미지 다운로드 테스트."""

import pytest

from app.integrations.dcinside import DcClient, DcFetchError, DcImage
from app.integrations.dcinside.images import download_images, resolve_image_url
from app.integrations.http import FetchError, FetchResult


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


def test_download_images_collects_warnings(responses, monkeypatch):
    monkeypatch.setattr("app.integrations.dcinside.images.settings.DC_MAX_IMAGES", 2)
    responses.extend(
        [
            FetchResult(
                url="a",
                status=200,
                headers={"content-type": "image/png"},
                content=b"\x89PNG\r\n\x1a\n",
            ),
            FetchError("RESPONSE_TOO_LARGE", "too big"),
        ]
    )
    images = [
        DcImage(url=f"https://dcimg1.dcinside.co.kr/viewimage.php?no={i}", order=i)
        for i in range(3)
    ]
    downloaded, warnings = download_images(images, DcClient())
    assert [image["order"] for image in downloaded] == [0]
    assert downloaded[0]["mime"] == "image/png"
    assert len(warnings) == 2
    assert "3장 중 2장" in warnings[-1]


def test_download_images_skips_non_image_responses(responses):
    responses.append(
        FetchResult(url="a", status=200, headers={"content-type": "image/jpeg"}, content=b"<html>")
    )
    image = DcImage(url="https://dcimg1.dcinside.co.kr/viewimage.php?no=1", order=0)
    downloaded, warnings = download_images([image], DcClient())
    assert downloaded == []
    assert "지원하지 않는 형식" in warnings[0]
