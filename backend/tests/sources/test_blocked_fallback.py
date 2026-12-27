"""A refused source answers with the permitted next steps, wherever it was refused."""

import pytest

from app.images import candidates
from app.integrations import source_fetch
from app.integrations.http import FetchResult
from app.sources import community, pages, product
from app.sources.errors import challenge_failure, http_failure
from app.sources.fallbacks import MAX_BLOCKED_URLS, blocked_source_fallback
from app.wiki import media
from tests.image_samples import png

URL = "https://seasonic.com/focus-gx/"
CHALLENGE = b"<html><title>Just a moment...</title></html>"
STEPS = ["official_manual_pdf", "alternate_source", "user_attachment"]


def test_fallback_shape():
    hint = blocked_source_fallback([URL, URL, "https://quasarzone.com/a"])
    assert [option["type"] for option in hint["options"]] == STEPS
    assert hint["blocked_hosts"] == ["seasonic.com", "quasarzone.com"]
    assert hint["blocked_urls"] == [URL, "https://quasarzone.com/a"]
    assert hint["reason"] == "access_denied" and hint["retry_same_url"] is False
    assert hint["options"][-1]["parameter"] == "photo"
    assert blocked_source_fallback([URL], challenge=True)["reason"] == "bot_challenge"


def test_fallback_is_bounded_and_survives_bad_urls():
    urls = ["https://[bad", *(f"https://s{n}.example/" for n in range(30))]
    hint = blocked_source_fallback(urls)
    assert len(hint["blocked_urls"]) == len(hint["blocked_hosts"]) == MAX_BLOCKED_URLS


@pytest.mark.parametrize("status", [401, 403, 406, 468])
def test_refusals_carry_a_fallback(status):
    failure = http_failure(URL, status)
    assert failure["error_type"] == "remote_block"
    assert failure["fallback"]["blocked_urls"] == [URL]


@pytest.mark.parametrize("status", [404, 429, 500])
def test_other_failures_do_not(status):
    assert "fallback" not in http_failure(URL, status)


@pytest.mark.parametrize("status", [403, 429, 503])
def test_a_challenge_is_recognized_whatever_its_status(status):
    failure = http_failure(URL, status, FetchResult(URL, status, {}, CHALLENGE))
    assert (failure["error_type"], failure["retryable"]) == ("remote_block", False)
    assert failure["fallback"]["reason"] == "bot_challenge"


def test_a_challenge_served_as_200():
    failure = challenge_failure(URL, 200, CHALLENGE.decode())
    assert failure["fallback"]["reason"] == "bot_challenge"


@pytest.mark.parametrize(
    "module,read", [(pages, pages.fetch_page_text), (product, product.fetch_product_source)]
)
def test_source_tools_return_the_fallback(monkeypatch, module, read):
    monkeypatch.setattr(module, "fetch", lambda url: FetchResult(url, 403, {}, CHALLENGE))
    out = read(URL)
    assert out["error_type"] == "remote_block"
    assert out["fallback"]["reason"] == "bot_challenge"
    assert [option["type"] for option in out["fallback"]["options"]] == STEPS


def test_post_images_return_the_structured_failure(monkeypatch):
    from app.sources import cache

    monkeypatch.setattr(cache, "cached_fetch", lambda url: FetchResult(url, 403))
    images, failure = community.fetch_post_images("https://quasarzone.com/bbs/1")
    assert images == [] and failure["fallback"]["blocked_hosts"] == ["quasarzone.com"]


# Images.


def test_blocked_image_reports_the_fallback(monkeypatch):
    monkeypatch.setattr(candidates, "fetch", lambda url, **kw: FetchResult(url, 403))
    content, check = candidates.fetch_external_image("https://cdn.example/a.png")
    assert content is None and check["error_code"] == "source_blocked"
    assert check["fallback"]["blocked_urls"] == ["https://cdn.example/a.png"]


def test_missing_image_has_no_fallback(monkeypatch):
    monkeypatch.setattr(candidates, "fetch", lambda url, **kw: FetchResult(url, 404))
    assert "fallback" not in candidates.fetch_external_image("https://cdn.example/a.png")[1]


def test_challenge_in_place_of_an_image(monkeypatch):
    monkeypatch.setattr(candidates, "fetch", lambda url, **kw: FetchResult(url, 200, {}, CHALLENGE))
    _, check = candidates.fetch_external_image("https://cdn.example/a.png")
    assert check["error_code"] == "invalid_image"
    assert check["fallback"]["reason"] == "bot_challenge"


def test_hotlinked_image_is_read_after_the_origin_retry(monkeypatch):
    image, seen = "https://img.quasarzone.com/a.png", []

    def fetch(url, *, headers, **options):
        seen.append(headers.get("Referer"))
        ok = headers.get("Referer") == "https://img.quasarzone.com/"
        return FetchResult(url, 200 if ok else 403, {}, png(1000, 800) if ok else b"")

    monkeypatch.setattr(source_fetch, "fetch", fetch)
    content, check = candidates.fetch_external_image(image, referer="https://review.example/p")
    assert content and check["status"] == "validated"
    assert seen == ["https://review.example/p", "https://img.quasarzone.com/"]


def test_registered_candidate_is_requested_as_its_page_would(monkeypatch):
    seen = []

    def fetch(url, **kw):
        seen.append(kw.get("headers"))
        return FetchResult(url, 403)

    monkeypatch.setattr(candidates, "fetch", fetch)
    fields = {"image_url": "https://cdn.example/a.png", "product_id": "psu:x"}
    row = candidates.register_external_candidate("alice", source_page_url=URL, **fields)
    assert seen == [{"Referer": URL}]
    assert row["error_code"] == "source_blocked" and row["fallback"]["reason"] == "access_denied"


# find_page_images and upload_wiki_image.


def html(url, *images):
    return {"url": url, "status": 200, "text": "".join(f'<img src="{i}">' for i in images)}


def image_check(url, *, referer=""):
    if "blocked" in url:
        return None, {"error_code": "source_blocked", "fallback": blocked_source_fallback([url])}
    return b"x", {"status": "validated", "mime": "image/png", "width": 1000, "height": 800}


def test_find_page_images_explains_blocked_pages(monkeypatch):
    answers = {
        URL: {"url": URL, "status": 403, "text": "", "challenge": False},
        "https://cf.example/p": {
            "url": "https://cf.example/p",
            "status": 403,
            "text": "",
            "challenge": True,
        },
    }
    monkeypatch.setattr(media, "default_html_fetcher", answers.__getitem__)
    result = media.find_page_images(list(answers))
    assert sorted(f["reason"] for f in result["failures"]) == ["http_403", "remote_block"]
    assert set(result["fallback"]["blocked_urls"]) == set(answers)
    assert result["fallback"]["reason"] == "bot_challenge"
    assert result["next_action"] == result["fallback"]["message"]


def test_find_page_images_explains_blocked_images(monkeypatch):
    images = ("https://cdn.example/blocked.png", "https://cdn.example/ok.png")
    monkeypatch.setattr(media, "default_html_fetcher", lambda url: html(url, *images))
    monkeypatch.setattr(media, "fetch_external_image", image_check)
    result = media.find_page_images([URL])
    assert [c["image_url"] for c in result["candidates"]] == [images[1]]
    assert result["fallback"]["blocked_urls"] == [images[0]]
    assert result["failures"] == [] and "next_action" not in result


def test_find_page_images_has_no_fallback_for_a_missing_page(monkeypatch):
    monkeypatch.setattr(
        media, "default_html_fetcher", lambda url: {"url": url, "status": 404, "text": ""}
    )
    result = media.find_page_images([URL])
    assert "fallback" not in result and "next_action" in result


class Session:
    username, wiki_cookies = "alice", {}


def test_blocked_upload_returns_the_fallback(monkeypatch):
    monkeypatch.setattr(media, "fetch_external_image", image_check)
    url = "https://cdn.example/blocked.png"
    result = media.upload_wiki_image(session=Session, page_title="X", image_url=url)
    assert result["status"] == "failed" and result["error_code"] == "source_blocked"
    assert result["fallback"]["blocked_urls"] == [url]


def test_blocked_batch_reports_one_fallback(monkeypatch):
    monkeypatch.setattr(media, "fetch_external_image", image_check)
    urls = [f"https://cdn{n}.example/blocked.png" for n in range(3)]
    result = media.upload_wiki_image(session=Session, page_title="X", image_urls=urls)
    assert result["fallback"]["blocked_urls"] == urls
    assert len(result["files"]) == 3 and all("fallback" not in f for f in result["files"])


def test_blocked_source_page_upload_returns_the_fallback(monkeypatch):
    failure = http_failure(URL, 403)
    monkeypatch.setattr(media, "fetch_post_images", lambda url, max_images: ([], failure))
    result = media.upload_wiki_image(
        session=Session, page_title="X", source_page_url=URL, extract_from_source_page=True
    )
    assert result["error_code"] == "source_blocked" and "HTTP 403" in result["message"]
    assert result["fallback"] == failure["fallback"]
