"""Referer handling for hotlink-protected sources, and never retrying a bot challenge."""

from dataclasses import replace

import pytest

from app.integrations import http, source_fetch
from app.integrations.http import FetchError, FetchResult
from tests.integrations.test_http import FakeResponse

IMAGE = "https://static.gigabyte.com/StaticFile/Image/board.png"
PAGE = "https://www.gigabyte.com/Motherboard/B850I"
CLOUDFLARE = b"<html><title>Just a moment...</title><script>window._cf_chl_opt={}</script></html>"


class Site:
    """Answers in order, or by a rule on the request headers, and records what was sent."""

    def __init__(self, *answers, rule=None):
        self.answers, self.rule, self.sent = list(answers), rule, []

    def __call__(self, url, *, headers=None, **options):
        self.sent.append((url, dict(headers or {}), options))
        answer = self.rule(headers) if self.rule else self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return replace(answer, url=answer.url or url)

    @property
    def referers(self):
        return [headers.get("Referer") for _, headers, _ in self.sent]


@pytest.fixture
def site(monkeypatch):
    def install(*answers, rule=None):
        fake = Site(*answers, rule=rule)
        monkeypatch.setattr(source_fetch, "fetch", fake)
        return fake

    return install


def answer(status, content=b"", headers=None, url=""):
    return FetchResult(url, status, headers or {}, content)


@pytest.mark.parametrize(
    "url,origin",
    [
        ("https://seasonic.com/focus-gx/", "https://seasonic.com/"),
        ("https://quasarzone.com/bbs/qf_vga/views/1", "https://quasarzone.com/"),
        (IMAGE, "https://static.gigabyte.com/"),
    ],
)
def test_hotlink_403_is_retried_once_with_the_site_origin(site, url, origin):
    fake = site(
        rule=lambda headers: answer(200, b"ok") if headers.get("Referer") == origin else answer(403)
    )
    assert source_fetch.fetch_page(url, timeout=3).content == b"ok"
    assert fake.referers == [None, origin]
    assert all(options == {"timeout": 3} for _, _, options in fake.sent)


def test_image_uses_its_page_first_then_its_own_site(site):
    fake = site(answer(403), answer(200, b"png"))
    result = source_fetch.fetch_image(IMAGE, headers={"Referer": PAGE})
    assert result.content == b"png"
    assert fake.referers == [PAGE, "https://static.gigabyte.com/"]


def test_a_second_403_is_returned_without_a_third_request(site):
    fake = site(answer(403), answer(403, b"still"))
    assert source_fetch.fetch_page(PAGE).content == b"still"
    assert len(fake.sent) == 2


def test_the_same_referer_is_not_sent_twice(site):
    fake = site(answer(403))
    assert source_fetch.fetch_image(IMAGE, headers={"Referer": source_fetch.site_origin(IMAGE)})
    assert len(fake.sent) == 1


@pytest.mark.parametrize("status", [200, 401, 404, 406, 429, 468, 500, 503])
def test_only_403_is_retried(site, status):
    fake = site(answer(status))
    assert source_fetch.fetch_page(PAGE).status == status
    assert len(fake.sent) == 1


@pytest.mark.parametrize(
    "content,headers",
    [
        (CLOUDFLARE, {}),
        (b"", {"cf-mitigated": "challenge"}),
        (b"", {"CF-Mitigated": " Challenge "}),
        (b"", {"x-amzn-waf-action": "captcha"}),
        (b"<div id=px-captcha>", {}),
        (b'<div class="g-recaptcha" data-sitekey="k"></div>', {}),
        (b'<div class="h-captcha"></div>', {}),
        (b'<script src="https://www.google.com/recaptcha/api.js"></script>', {}),
        (b'<script src="https://js.hcaptcha.com/1/api.js"></script>', {}),
        (b'<div class="cf-turnstile"></div>', {}),
        (b"<altcha-widget></altcha-widget>", {}),
        (b"<title>CAPTCHA</title>", {}),
        (b"<h1>Please verify you are a human</h1>", {}),
        ("<title>자동등록방지</title>".encode(), {}),
        (
            "<p>로봇이 아닙니다</p>".encode("euc-kr"),
            {"content-type": "text/html; charset=euc-kr"},
        ),
        (b"x" * 60_000 + b"<div class=g-recaptcha>", {}),
    ],
)
def test_a_bot_challenge_is_never_retried(site, content, headers):
    fake = site(answer(403, content, headers))
    result = source_fetch.fetch_page(PAGE)
    assert result.status == 403 and source_fetch.is_challenge_response(result)
    assert len(fake.sent) == 1


def test_a_challenge_after_the_retry_is_returned(site):
    fake = site(answer(403), answer(403, CLOUDFLARE))
    assert source_fetch.is_challenge_response(source_fetch.fetch_page(PAGE))
    assert len(fake.sent) == 2


ARTICLE = b"<p>" + b"The fan bracket fits 120 mm fans and slim radiators. " * 20 + b"</p>"


@pytest.mark.parametrize(
    "content,headers,expected",
    [
        # An explicit header decides at any status, however much text comes with it.
        (ARTICLE, {"cf-mitigated": "challenge"}, True),
        (b"\x89PNG", {"cf-mitigated": "challenge", "content-type": "image/png"}, True),
        (CLOUDFLARE, {}, True),
        (b"<title>Security CAPTCHA</title><p>Type the letters.</p>", {}, True),
        (b'<form><div class="g-recaptcha"></div></form>', {}, True),
        (b"<altcha-widget></altcha-widget>", {}, True),
        # Ordinary pages load the same scripts for their forms or write about them.
        (ARTICLE + b'<div class="g-recaptcha"></div>', {}, False),
        (b"<title>How a CAPTCHA works</title>" + ARTICLE, {}, False),
        (
            b'<meta property="og:image" content="/a.png"><script src="/recaptcha/api.js"></script>',
            {},
            False,
        ),
        (b"\x89PNG g-recaptcha", {"content-type": "image/png"}, False),
        (b"", {"cf-mitigated": "none"}, False),
        (b"<p>short page</p>", {}, False),
    ],
)
def test_challenges_served_as_200(content, headers, expected):
    assert source_fetch.is_challenge_response(answer(200, content, headers)) is expected


ROBOT_CHECK = "<title>Robot Check</title><h1>Human Verification</h1>"
STANDALONE = "<h1>Verify you are human</h1><p>Please solve the CAPTCHA to continue.</p>"
CAPTCHA_FORM = '<form><input name="email"><div class="g-recaptcha"></div>{}</form>'
GATES = [
    ROBOT_CHECK,
    STANDALONE,
    "<h1>Verify you are <b>human</b></h1>",
    "<p>Let's confirm you&#39;re not a robot</p>",
    "<p>Confirm that you’re not a bot</p>",
    "<p>Verifying you are human. This may take a few seconds.</p>",
    "<h2>Are you a robot?</h2>",
    "<p>Please complete the security check to access example.com</p>",
    "<p>Checking your browser before accessing example.com</p>",
    "<p>CAPTCHA verification</p>",
    "<title>Just a moment...</title>",
    "<title>자동입력 방지</title>",
    "<p>계속하려면 보안문자를 입력하세요.</p>",
    "<p>사람인지 확인하고 있습니다.</p>",
    '<img src="/logo.png"><div class="g-recaptcha"></div>',
    '<img src="/logo.png"><h1>Verify you are human</h1>',
    CAPTCHA_FORM.format(""),
    "<form><p>Verify you are human</p></form>",
    '<title>shop.example</title><form><div class="h-captcha"></div></form>',
    '<p>One more step to reach the shop you asked for</p><div class="cf-turnstile"></div>',
]
SPECS = "<h1>EK-Nucleus CR240</h1><p>Radiator 277 x 120 x 27 mm</p>"
CONTENT = [
    SPECS + '<img src="/cr240.jpg">' + CAPTCHA_FORM.format(""),
    SPECS + '<img src="/cr240.jpg">' + CAPTCHA_FORM.format("<p>Confirm you are not a robot</p>"),
    SPECS + CAPTCHA_FORM.format("").replace("g-recaptcha", "h-captcha"),
    SPECS + '<script src="https://www.google.com/recaptcha/api.js"></script>',
    SPECS + '<script src="/cdn-cgi/challenge-platform/h/b/scripts/jsd/main.js"></script>',
    '<img src="/cr240.jpg">' + CAPTCHA_FORM.format(""),
    '<img src="/cr240.jpg"><div class="g-recaptcha"></div>',
    "<title>로봇청소기</title><p>The arm moves in just a moment.</p>",
    "<h1>Checkout</h1><p>Robot checkers and human-sized desks</p>",
    "<!-- verify you are human -->" + SPECS,
]


@pytest.mark.parametrize("status", [200, 202, 403, 405, 429, 503])
@pytest.mark.parametrize("html", GATES)
def test_a_gate_is_recognized_at_every_status(status, html):
    assert source_fetch.is_challenge(status, {}, html)


@pytest.mark.parametrize("html", CONTENT)
def test_a_short_page_with_its_own_content_is_not_a_gate(html):
    assert not source_fetch.is_challenge(200, {}, html)


def test_a_plain_refusal_is_not_a_challenge():
    html = "<title>403 Forbidden</title><h1>Forbidden</h1><p>You don't have permission.</p>"
    assert not source_fetch.is_challenge(403, {}, html)


def test_a_robot_check_403_is_not_retried(site):
    fake = site(answer(403, ROBOT_CHECK.encode()))
    source_fetch.fetch_page(PAGE)
    assert len(fake.sent) == 1


def test_retry_uses_the_origin_that_refused_after_a_redirect(monkeypatch):
    """start.example only redirects; cdn.example is the site whose hotlink check must pass."""
    monkeypatch.setattr(http, "resolve_host", lambda host: ["93.184.216.34"])
    start, final = "https://start.example/img", "https://cdn.example/img.jpg"
    requests = []

    class Session:
        def get(self, url, *, headers, **kwargs):
            requests.append((url, headers.get("Referer")))
            if url == start:
                return FakeResponse(302, headers={"Location": final}, url=url)
            ok = headers.get("Referer") == "https://cdn.example/"
            return FakeResponse(200 if ok else 403, b"img" if ok else b"", url=url)

    result = source_fetch.fetch_image(start, session=Session(), headers={"Referer": PAGE})
    assert (result.status, result.content, result.url) == (200, b"img", final)
    assert requests == [
        (start, PAGE),
        (final, PAGE),
        (start, "https://cdn.example/"),
        (final, "https://cdn.example/"),
    ]


def test_a_failed_retry_keeps_the_403(site):
    site(answer(403), FetchError("FETCH_TIMEOUT", "slow"))
    assert source_fetch.fetch_page(PAGE).status == 403


def test_a_first_failure_is_raised(site):
    site(FetchError("FETCH_TIMEOUT", "slow"))
    with pytest.raises(FetchError):
        source_fetch.fetch_page(PAGE)


def test_accept_headers_match_what_is_read(site):
    fake = site(answer(200), answer(200))
    source_fetch.fetch_page(PAGE)
    source_fetch.fetch_image(IMAGE)
    page, image = (headers for _, headers, _ in fake.sent)
    assert page["Accept"].startswith("text/html") and image["Accept"].startswith("image/")
    # inspect_image cannot read these, so a negotiating CDN must not be offered them.
    assert "avif" not in image["Accept"] and "svg" not in image["Accept"]
    assert all("ko-KR" in headers["Accept-Language"] for headers in (page, image))


@pytest.mark.parametrize("url", ["", "ftp://a.example/x", "https://", "https://a.example:bad/"])
def test_no_origin_without_a_web_address(url):
    assert source_fetch.site_origin(url) == ""


def test_origin_keeps_the_port_and_drops_credentials():
    assert source_fetch.site_origin("http://u:p@a.example:8080/x?y") == "http://a.example:8080/"
    assert source_fetch.site_origin("https://[2606:4700::1]/x") == "https://[2606:4700::1]/"


def test_public_user_agent_has_browser_tokens_and_still_names_the_service():
    with http.build_public_session() as session:
        agent = session.headers["User-Agent"]
    assert agent.startswith("Mozilla/5.0 ") and "Chrome/" in agent and "Safari/" in agent
    assert "WikiAIExtensionBot/1.0" in agent and "compatible" in agent
    with http.build_session() as trusted:
        assert trusted.headers["User-Agent"] == http.USER_AGENT


def test_the_retry_checks_the_destination_again(monkeypatch):
    """A redirect behind the Referer check must not reach a private address."""
    table = {"private.example": ["10.0.0.1"]}
    monkeypatch.setattr(http, "resolve_host", lambda host: table.get(host, ["93.184.216.34"]))
    replies = [
        FakeResponse(403),
        FakeResponse(302, headers={"Location": "http://private.example/x"}),
    ]
    urls = []

    class Session:
        def get(self, url, **kwargs):
            urls.append(url)
            return replies.pop(0)

    assert source_fetch.fetch_page(PAGE, session=Session()).status == 403
    assert urls == [PAGE, PAGE]


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_page_with_a_captcha_notice_is_not_a_challenge(status):
    html = (
        "<title>Page not found</title><h1>404</h1><p>We could not find that page.</p>"
        "<footer>This site is protected by reCAPTCHA. Security check by our partner.</footer>"
    )
    assert not source_fetch.is_challenge(status, {}, html)
    assert source_fetch.is_challenge(status, {}, CLOUDFLARE.decode())


def test_gate_titles_only_count_in_the_title():
    body = "<h1>Access denied</h1><p>Just a moment of your time: attention required.</p>"
    assert not source_fetch.is_challenge(403, {}, "<title>Forbidden</title>" + body)
    assert source_fetch.is_challenge(403, {}, "<title>Just a moment...</title>" + body)
