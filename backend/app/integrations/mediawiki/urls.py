"""Build server API URLs and browser page/edit URLs."""

from __future__ import annotations

from urllib.parse import ParseResult, parse_qsl, quote, urlencode, urlparse, urlsplit, urlunsplit

from app.core.config import settings
from app.integrations.mediawiki.errors import MediaWikiNotConfigured


def _site() -> ParseResult:
    if not settings.MW_SITE_URL.strip():
        raise MediaWikiNotConfigured()
    return urlparse(settings.MW_SITE_URL.strip())


def script_path(parsed: ParseResult) -> str:
    """Return the slash-terminated script path required by mwclient."""
    path = parsed.path or "/"
    return path if path.endswith("/") else path + "/"


def site_parts() -> tuple[str, str, str]:
    """Return the server connection's (scheme, host, script path)."""
    parsed = _site()
    return parsed.scheme or "https", parsed.netloc, script_path(parsed)


def api_url() -> str:
    """Build the api.php URL. If MW_SITE_URL is HTTP and MW_PUBLIC_URL is HTTPS, use the public
    HTTPS URL: with $wgForceHTTPS, CSRF tokens from internal HTTP can fail as badtoken.
    """
    site = _site()
    public = settings.MW_PUBLIC_URL.strip()
    parsed = urlparse(public) if site.scheme == "http" and public.startswith("https://") else site
    return f"{parsed.scheme}://{parsed.netloc}{script_path(parsed)}api.php"


def _public_parts() -> tuple[str, str, str]:
    site = _site()
    if not settings.MW_PUBLIC_URL.strip():
        return site.scheme, site.netloc, script_path(site)
    public = urlparse(settings.MW_PUBLIC_URL.strip())
    return public.scheme or site.scheme, public.netloc, script_path(public)


def page_url(title: str) -> str:
    """Return the browser-facing page URL."""
    scheme, host, path = _public_parts()
    return f"{scheme}://{host}{path}index.php/{quote(title.replace(' ', '_'), safe=':')}"


def with_query(url: str, **parameters) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({k: str(v) for k, v in parameters.items() if v is not None})
    return urlunsplit(parts._replace(query=urlencode(query)))


def edit_url(title: str) -> str:
    """Return the browser-facing edit URL."""
    return with_query(page_url(title), action="edit")
