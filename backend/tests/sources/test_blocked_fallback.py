"""A refused source answers with the permitted next steps, wherever it was refused."""

import pytest

from app.core.config import settings
from app.images import acquisition, candidates, judgment, rights
from app.integrations import http, source_fetch
from app.integrations.http import FetchResult
from app.sources import cache, community, pages, product
from app.sources.errors import challenge_failure, http_failure
from app.sources.fallbacks import MAX_BLOCKED_URLS, blocked_source_fallback
from app.wiki import media
from tests.image_samples import png
from tests.integrations.test_http import FakeResponse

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
    assert check["error_code"] == "source_blocked"
    assert check["fallback"]["reason"] == "bot_challenge"


def test_html_that_mentions_a_captcha_in_place_of_an_image(monkeypatch):
    page = b"<html>CAPTCHA</html>"
    monkeypatch.setattr(candidates, "fetch", lambda url, **kw: FetchResult(url, 200, {}, page))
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
        URL: FetchResult(URL, 403),
        "https://cf.example/p": FetchResult("https://cf.example/p", 403, {}, CHALLENGE),
    }
    monkeypatch.setattr(acquisition, "fetch", lambda url, **kw: answers[url])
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


# The whole path, counting requests on the wire.

RECAPTCHA = b'<html><body><div class="g-recaptcha" data-sitekey="k"></div></body></html>'
TITLE = b"<html><title>CAPTCHA</title></html>"
MITIGATED = {"cf-mitigated": "challenge"}
ROBOT_CHECK = b"<title>Robot Check</title><h1>Human Verification</h1>"
STANDALONE = b"<h1>Verify you are human</h1><p>Please solve the CAPTCHA to continue.</p>"
ARTICLE = b"<main>" + b"Focus GX is a fully modular power supply. " * 40 + b"</main>"
CHALLENGES = [
    pytest.param(403, RECAPTCHA, {}, id="403-recaptcha"),
    pytest.param(403, TITLE, {}, id="403-captcha-title"),
    pytest.param(403, b"", MITIGATED, id="403-header"),
    pytest.param(403, ROBOT_CHECK, {}, id="403-robot-check"),
    pytest.param(503, ROBOT_CHECK, {}, id="503-robot-check"),
    pytest.param(200, ROBOT_CHECK, {}, id="200-robot-check"),
    pytest.param(200, STANDALONE, {}, id="200-standalone"),
    pytest.param(500, RECAPTCHA, {}, id="500-recaptcha"),
    pytest.param(503, b"", MITIGATED, id="503-header"),
    pytest.param(503, TITLE, {}, id="503-captcha-title"),
    pytest.param(200, ARTICLE, MITIGATED, id="200-header"),
]


@pytest.fixture
def wire(monkeypatch, tmp_path):
    """The real fetch stack over a fake session; returns the list of requests it sent."""
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(tmp_path / "cache.sqlite"))
    monkeypatch.setattr(cache, "_pace", lambda host: None)
    monkeypatch.setattr(http, "resolve_host", lambda host: ["93.184.216.34"])

    def install(status, body=b"", headers=None):
        sent = []

        class Session(http.requests.Session):
            def get(self, url, **kwargs):
                sent.append((url, kwargs["headers"].get("Referer")))
                return FakeResponse(status, body, headers, url)

        for module in (http, acquisition, candidates, rights):
            monkeypatch.setattr(module, "build_public_session", lambda headers=None: Session())
        return sent

    return install


@pytest.mark.parametrize("status,body,headers", CHALLENGES)
@pytest.mark.parametrize("read", [pages.fetch_page_text, product.fetch_product_source])
def test_challenged_page_is_requested_once_and_reported(wire, read, status, body, headers):
    sent = wire(status, body, headers)
    out = read(URL)
    assert sent == [(URL, None)]
    assert (out["success"], out["error_type"], out["retryable"]) == (False, "remote_block", False)
    assert out["fallback"]["reason"] == "bot_challenge"


@pytest.mark.parametrize("status,body,headers", CHALLENGES)
def test_challenged_page_is_requested_once_by_find_page_images(wire, status, body, headers):
    sent = wire(status, body, headers)
    result = media.find_page_images([URL])
    assert sent == [(URL, None)]
    assert result["failures"] == [{"url": URL, "reason": "remote_block"}]
    assert result["fallback"]["reason"] == "bot_challenge" and result["candidates"] == []


@pytest.mark.parametrize("status,body,headers", CHALLENGES)
def test_challenged_post_page_is_requested_once_by_an_upload(wire, status, body, headers):
    sent = wire(status, body, headers)
    result = media.upload_wiki_image(
        session=Session, page_title="X", source_page_url=URL, extract_from_source_page=True
    )
    assert sent == [(URL, None)]
    assert result["error_code"] == "source_blocked"
    assert result["fallback"]["reason"] == "bot_challenge"


@pytest.mark.parametrize(
    "status,body,headers",
    [*CHALLENGES, pytest.param(200, png(1000, 800), MITIGATED, id="200-header-with-image")],
)
def test_challenged_image_is_requested_once_by_an_upload(wire, status, body, headers):
    sent = wire(status, body, headers)
    image = "https://cdn.example/a.png"
    result = media.upload_wiki_image(
        session=Session, page_title="X", image_url=image, source_page_url=URL
    )
    assert sent == [(image, URL)]
    assert result["status"] == "failed" and result["error_code"] == "source_blocked"
    assert result["fallback"]["reason"] == "bot_challenge"


@pytest.mark.parametrize("status,body,headers", CHALLENGES)
def test_challenge_is_not_read_as_a_page_or_as_rights_evidence(wire, status, body, headers):
    sent = wire(status, body, headers)
    with pytest.raises(ConnectionError, match="remote_block"):
        acquisition.default_html_fetcher(URL)
    record = {"source_page_url": URL, "reuse_basis_type": "manufacturer_media_kit"}
    assert rights.assess_rights(record)["rights_status"] == "needs_review"
    assert sent == [(URL, None)] * 2


def test_challenge_is_cached_instead_of_asked_again(wire):
    sent = wire(503, b"", MITIGATED)
    assert pages.fetch_page_text(URL)["fallback"] == pages.fetch_page_text(URL)["fallback"]
    assert len(sent) == 1


def test_plain_failures_keep_their_single_retry(wire):
    sent = wire(503)
    assert pages.fetch_page_text(URL)["error_type"] == "unknown"
    assert sent == [(URL, None)] * 2
    sent = wire(403)
    assert pages.fetch_page_text(URL + "b")["fallback"]["reason"] == "access_denied"
    assert sent == [(URL + "b", None), (URL + "b", "https://seasonic.com/")]


def test_a_short_product_page_with_a_captcha_contact_form_is_read(wire, monkeypatch):
    image = "https://seasonic.com/img/cr240.jpg"
    page = f"""<h1>EK-Nucleus CR240</h1><p>Radiator 277 x 120 x 27 mm</p><img src="{image}">
        <form><input name="email"><div class="g-recaptcha"></div></form>"""
    sent = wire(200, page.encode())
    monkeypatch.setattr(media, "fetch_external_image", image_check)
    result = media.find_page_images([URL])
    assert [c["image_url"] for c in result["candidates"]] == [image]
    assert result["failures"] == [] and "fallback" not in result
    out = pages.fetch_page_text(URL)
    assert out["success"] and "277 x 120 x 27 mm" in out["text"] and "fallback" not in out
    assert sent == [(URL, None)] * 2


@pytest.mark.parametrize("status", [403, 429])
def test_a_private_refusal_is_remembered_without_its_cookie(wire, status):
    sent = wire(
        status,
        CHALLENGE,
        {"Cache-Control": "private, no-store", "Set-Cookie": "__cf_bm=secret; path=/"},
    )
    for _ in range(2):
        assert cache.cached_fetch(URL).status == status
    assert len(sent) == 1
    with cache.connect() as conn:
        rows = [row[0] for row in conn.execute("SELECT result_json FROM source_cache")]
    assert len(rows) == 1 and "__cf_bm" not in rows[0]


def test_observed_images_are_requested_with_their_page():
    calls = []

    def fetcher(url, referer=""):
        calls.append((url, referer))
        return None, {}

    judgment.fetch_from_page(fetcher, "https://cdn.example/a.png", URL)
    assert calls == [("https://cdn.example/a.png", URL)]
    assert judgment.fetch_from_page(lambda url: url, "one-argument", URL) == "one-argument"
