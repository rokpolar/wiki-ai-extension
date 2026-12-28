"""Read public product, press and community pages the way a browser would ask for them.

Hotlink-protected sites answer 403 when a request carries no Referer. These helpers send
ordinary Accept headers and, after a plain 403, repeat the request once with the Referer of the
site that refused it. That is the only retry: a bot-protection challenge or CAPTCHA is an answer,
so it is returned as is and never retried or solved. The User-Agent keeps naming this service.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from html import unescape
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from app.integrations.http import FetchError, FetchResult, fetch

ACCEPT_LANGUAGE = "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7"
PAGE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": ACCEPT_LANGUAGE,
}
# Only formats inspect_image can read; a server that negotiates must not pick AVIF or SVG.
IMAGE_HEADERS = {
    "Accept": "image/webp,image/png,image/jpeg,image/gif,*/*;q=0.5",
    "Accept-Language": ACCEPT_LANGUAGE,
}

# Headers that say the response is a challenge, whatever its status or body.
_CHALLENGE_HEADERS = {
    "cf-mitigated": frozenset({"challenge"}),
    "x-amzn-waf-action": frozenset({"challenge", "captcha"}),
}
# One vocabulary for every status, so a page recognized as a challenge at 200 is also one at 403.
# Markup only a protection service writes. Cloudflare adds its "jsd" script to ordinary pages too.
_VENDOR = re.compile(
    r"_Incapsula_Resource|/cdn-cgi/challenge-platform(?![^\"'\s]*/jsd/)|cf-chl-|cf_chl_"
    r"|px-?captcha|_sec/cp_challenge|captcha-delivery\.com",
    re.I,
)
# Wording that asks the visitor to prove something before going on.
_GATE = re.compile(
    r"\b(?:verify|confirm|prov|check|mak|ensur)(?:e|ing)?(?: sure)?(?: that| if| whether)? "
    r"you(?:['’]re| are) (?:an? )?(?:real )?(?:human|person|not (?:an? )?(?:ro)?bot)\b"
    r"|\b(?:i['’]m|i am|you(?:['’]re| are)) not a (?:ro)?bot\b|\bare you (?:an? )?(?:human|(?:ro)?bot)\b"
    r"|\b(?:human|(?:ro)?bot|captcha) (?:verification|check|challenge|required)\b"
    r"|\b(?:solv|complet|enter|pass)(?:e|ing)? (?:the|this|a) (?:captcha|security check)\b"
    r"|\bchecking your browser\b|\bprove your humanity\b"
    r"|로봇이 아닙니다|로봇이 아님을|사람인지 확인|보안\s?문자|자동\s?(?:등록|입력)\s?방지",
    re.I,
)
# Too common in ordinary text to count anywhere but in a title.
_GATE_TITLE = re.compile(r"captcha|just a moment|attention required", re.I)
_WIDGET = re.compile(
    r"g-recaptcha|h-captcha|cf-turnstile|<altcha-widget|geetest|recaptcha/(?:api|enterprise)\.js"
    r"|hcaptcha\.com/1/api\.js|challenges\.cloudflare\.com",
    re.I,
)
_WIDGET_ELEMENT = ".g-recaptcha, .h-captcha, .cf-turnstile, altcha-widget"
# On a refused request a bare mention is enough: not retrying a plain 403 costs little, repeating
# a request past a CAPTCHA is not allowed.
_MENTION = re.compile(r"captcha|turnstile|altcha|datadome|ddos-guard|_Incapsula_", re.I)
_TITLE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.S | re.I)
_MARKUP = re.compile(r"<!--.*?-->|<script.*?</script>|<style.*?</style>|<[^>]+>", re.S | re.I)
_DECORATION = re.compile(r"logo|icon|captcha|spinner|loading", re.I)
# A challenge says little; a longer 200 page has its own content whatever scripts it loads.
_MAX_INTERSTITIAL_TEXT = 400
_MIN_CONTENT_TEXT = 20
_BINARY_TYPES = ("image/", "video/", "audio/", "application/pdf", "application/octet-stream")


def _visible_text(markup: str) -> str:
    return " ".join(unescape(_MARKUP.sub(" ", markup)).split())


def mentions_challenge(html: str) -> bool:
    """Any sign of a challenge. Meant for responses that already failed to be the resource."""
    html = html or ""
    if any(pattern.search(html) for pattern in (_VENDOR, _WIDGET, _MENTION)):
        return True
    title = _TITLE.search(html)
    return bool(
        _GATE.search(_visible_text(html))
        or (title and _GATE_TITLE.search(_visible_text(title.group(1))))
    )


def _is_interstitial(html: str) -> bool:
    """Whether a page is a challenge gate rather than a page that merely has a CAPTCHA form."""
    if not mentions_challenge(html) or len(_visible_text(html)) > _MAX_INTERSTITIAL_TEXT:
        return False
    if _VENDOR.search(html):
        return True
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ") if soup.title else ""
    if _GATE_TITLE.search(title):
        return True
    has_widget = bool(_WIDGET.search(html))
    standalone_widget = any(
        node.find_parent("form") is None for node in soup.select(_WIDGET_ELEMENT)
    )
    has_media = bool(
        soup.select_one('meta[property="og:image"], script[type="application/ld+json"]')
    ) or any(
        not _DECORATION.search(str(image)) and image.find_parent("form") is None
        for image in soup.find_all("img")
    )
    whole = _visible_text(html)
    for form in soup.find_all("form"):
        form.decompose()
    outside = _visible_text(str(soup))
    if _GATE.search(outside):
        return True
    if has_media:
        return False
    if standalone_widget:
        return True
    # What is left asks for proof, or shows a widget, only inside a form.
    own_text = outside.removeprefix(" ".join(title.split())).strip()
    return len(own_text) < _MIN_CONTENT_TEXT and (has_widget or bool(_GATE.search(whole)))


def is_challenge(status: int, headers: Mapping[str, str] | None, html: str) -> bool:
    """Whether bot protection or a CAPTCHA answered instead of the requested resource.

    The one definition used before every retry and before any response is read as content.
    """
    sent = {str(key).lower(): str(value).strip().lower() for key, value in (headers or {}).items()}
    if any(sent.get(name) in values for name, values in _CHALLENGE_HEADERS.items()):
        return True
    # A styled "not found" page may carry the site's own CAPTCHA notice, like any ordinary page.
    if 200 <= status < 300 or status in {404, 410}:
        return _is_interstitial(html or "")
    return mentions_challenge(html)


def is_challenge_response(result: FetchResult) -> bool:
    """is_challenge() for a fetched response; the bytes of a real file are not searched."""
    content_type = result.headers.get("content-type", "").strip().lower()
    is_file = content_type.startswith(_BINARY_TYPES) and not result.content.lstrip().startswith(
        b"<"
    )
    return is_challenge(result.status, result.headers, "" if is_file else result.text)


def site_origin(url: str) -> str:
    """``https://host/`` of a URL, or an empty string when it has none."""
    try:
        parts = urlsplit(url or "")
        host, port = parts.hostname, parts.port
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not host:
        return ""
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host}{f':{port}' if port else ''}/"


def _fetch_with_referer(
    url: str, base: dict[str, str], headers: dict[str, str] | None, options: dict
) -> FetchResult:
    sent = {**base, **(headers or {})}
    result = fetch(url, headers=sent, **options)
    if result.status != 403 or is_challenge_response(result):
        return result
    # The site that refused, which after a redirect is not the one first asked. fetch() checked
    # that address, and checks every hop again on the second try.
    origin = site_origin(result.url or url)
    if not origin or sent.get("Referer") == origin:
        return result
    try:
        return fetch(url, headers={**sent, "Referer": origin}, **options)
    except FetchError:
        return result  # the 403 says more about the source than a failed second try


def fetch_page(url: str, *, headers: dict[str, str] | None = None, **options) -> FetchResult:
    """fetch() for an HTML page, with one site-origin Referer retry after a plain 403."""
    return _fetch_with_referer(url, PAGE_HEADERS, headers, options)


def fetch_image(url: str, *, headers: dict[str, str] | None = None, **options) -> FetchResult:
    """fetch() for an image. Pass the page it was found on as ``headers["Referer"]``."""
    return _fetch_with_referer(url, IMAGE_HEADERS, headers, options)
