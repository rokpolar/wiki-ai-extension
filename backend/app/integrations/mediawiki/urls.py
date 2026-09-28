"""위키 URL 조립 — 서버용 API URL과 브라우저용 문서·편집 URL."""

from __future__ import annotations

from urllib.parse import ParseResult, quote, urlparse

from app.core.config import settings
from app.integrations.mediawiki.errors import MediaWikiNotConfigured


def _site() -> ParseResult:
    if not settings.MW_SITE_URL.strip():
        raise MediaWikiNotConfigured()
    return urlparse(settings.MW_SITE_URL.strip())


def script_path(parsed: ParseResult) -> str:
    """mwclient가 요구하는, 슬래시로 끝나는 스크립트 경로."""
    path = parsed.path or "/"
    return path if path.endswith("/") else path + "/"


def site_parts() -> tuple[str, str, str]:
    """서버가 접속할 (scheme, host, script path)."""
    parsed = _site()
    return parsed.scheme or "https", parsed.netloc, script_path(parsed)


def api_url() -> str:
    """서버가 호출할 api.php URL.

    위키가 $wgForceHTTPS=true 이면 HTTP 내부 URL로 받은 CSRF 토큰이 무효(badtoken)가 되므로,
    MW_SITE_URL이 http이고 MW_PUBLIC_URL이 https이면 공개 HTTPS URL을 사용한다.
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
    """브라우저에서 열 문서 보기 URL."""
    scheme, host, path = _public_parts()
    return f"{scheme}://{host}{path}index.php?title={quote(title.replace(' ', '_'))}"


def edit_url(title: str) -> str:
    """브라우저에서 열 편집 화면 URL."""
    return f"{page_url(title)}&action=edit"
