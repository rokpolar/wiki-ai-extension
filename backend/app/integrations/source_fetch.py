"""Read public product, press and community pages the way a browser would ask for them.

Hotlink-protected sites answer 403 when a request carries no Referer. These helpers send
ordinary Accept headers and, after a plain 403, repeat the request once with the Referer of the
site that hosts the resource. That is the only retry: a bot-protection challenge is an answer,
so it is returned as is and never retried or solved. The User-Agent keeps naming this service.
"""

from __future__ import annotations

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

# Bot-protection interstitials, whatever status they are served with.
CHALLENGE_MARKERS = (
    "_Incapsula_Resource",
    "/cdn-cgi/challenge-platform",
    "cf-chl-",
    "<title>Just a moment...</title>",
    "Attention Required! | Cloudflare",
    "px-captcha",
    "_pxCaptcha",
    "/_sec/cp_challenge",
)
_CHALLENGE_HEAD = 20000


def has_challenge_marker(html: str) -> bool:
    head = (html or "")[:_CHALLENGE_HEAD]
    return any(marker in head for marker in CHALLENGE_MARKERS)


def is_challenge_response(result: FetchResult) -> bool:
    """Whether a refused request was answered by bot protection rather than by a plain 403."""
    if 200 <= result.status < 300:
        return False
    headers = {str(key).lower(): str(value) for key, value in result.headers.items()}
    if headers.get("cf-mitigated", "").strip().lower() == "challenge":
        return True
    return has_challenge_marker(result.content[:_CHALLENGE_HEAD].decode("utf-8", "replace"))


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
    origin = site_origin(url)
    if (
        result.status != 403
        or not origin
        or sent.get("Referer") == origin
        or is_challenge_response(result)
    ):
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
