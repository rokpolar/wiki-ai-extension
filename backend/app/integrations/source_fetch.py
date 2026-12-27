"""Read public product, press and community pages the way a browser would ask for them.

Hotlink-protected sites answer 403 when a request carries no Referer. These helpers send
ordinary Accept headers and, after a plain 403, repeat the request once with the Referer of the
site that refused it. That is the only retry: a bot-protection challenge or CAPTCHA is an answer,
so it is returned as is and never retried or solved. The User-Agent keeps naming this service.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import urlsplit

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
# On a refused request any mention is enough: not retrying a plain 403 costs little, repeating a
# request past a CAPTCHA is not allowed.
_MENTION = re.compile(
    r"captcha|turnstile|geetest|_Incapsula_|/cdn-cgi/challenge|cf-chl-|cf_chl_|_sec/cp_challenge"
    r"|datadome|ddos-guard|<title>\s*Just a moment|Attention Required! \| Cloudflare"
    r"|checking your browser|(?:verify|confirm)(?:ing)? (?:that )?you(?:'re| are) (?:a )?(?:human|not a)"
    r"|are you (?:a )?(?:human|robot)|altcha"
    r"|로봇이 아닙니다|보안\s?문자|자동\s?(?:등록|입력)\s?방지",
    re.I,
)
# A 2xx answer is a challenge only when it has next to no text of its own: ordinary pages load
# the same scripts for their forms.
_INTERSTITIAL = re.compile(
    r"_Incapsula_Resource|/cdn-cgi/challenge-platform|cf-chl-|cf_chl_|px-?captcha|_sec/cp_challenge"
    r"|Attention Required! \| Cloudflare"
    r"|<title[^>]*>[^<]*(?:captcha|just a moment|robot check|(?:human|bot) verification"
    r"|verify you are|are you (?:a )?(?:human|robot)|로봇|보안\s?문자|자동\s?(?:등록|입력)\s?방지)",
    re.I,
)
_WIDGET = re.compile(
    r"g-recaptcha|h-captcha|cf-turnstile|<altcha-widget|geetest|recaptcha/(?:api|enterprise)\.js"
    r"|hcaptcha\.com/1/api\.js|challenges\.cloudflare\.com",
    re.I,
)
# Product metadata means a script-rendered product page that merely loads a widget.
_PAGE_METADATA = re.compile(r"og:image|application/ld\+json", re.I)
_MARKUP = re.compile(r"<script.*?</script>|<style.*?</style>|<[^>]+>", re.S | re.I)
_MAX_INTERSTITIAL_TEXT = 400
_BINARY_TYPES = ("image/", "video/", "audio/", "application/pdf", "application/octet-stream")


def mentions_challenge(html: str) -> bool:
    return bool(_MENTION.search(html or ""))


def is_challenge(status: int, headers: Mapping[str, str] | None, html: str) -> bool:
    """Whether bot protection or a CAPTCHA answered instead of the requested resource.

    The one definition used before every retry and before any response is read as content.
    """
    sent = {str(key).lower(): str(value).strip().lower() for key, value in (headers or {}).items()}
    if any(sent.get(name) in values for name, values in _CHALLENGE_HEADERS.items()):
        return True
    if not 200 <= status < 300:
        return mentions_challenge(html)
    html = html or ""
    if not _INTERSTITIAL.search(html) and (not _WIDGET.search(html) or _PAGE_METADATA.search(html)):
        return False
    return len(" ".join(_MARKUP.sub(" ", html).split())) <= _MAX_INTERSTITIAL_TEXT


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
