"""Shared public-page extraction. Fetch success is distinct from claim verification."""

import re
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup


def source_url(value):
    text = (value or "").strip()
    link = re.fullmatch(r"\[[^\]]*\]\((https?://\S+)\)", text)
    if link:
        text = link[1]
    try:
        parts = urlsplit(text)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            raise ValueError()
    except ValueError as exc:
        raise ValueError("공인 HTTP(S) 순수 URL 또는 전체 Markdown 링크가 필요합니다.") from exc
    return text


def extract_readable(html, url, max_chars=30000):
    soup = BeautifulSoup(html, "html.parser")
    link_errors = []

    def resolve_link(href):
        if not href:
            return None
        try:
            return source_url(urljoin(url, href))
        except ValueError:
            # A bad optional link must not discard readable product facts.
            if len(link_errors) < 100:
                link_errors.append({"code": "invalid_link", "href": str(href)[:500]})
            return None

    canonical = soup.find("link", rel="canonical")
    canonical_url = resolve_link(canonical.get("href", "")) if canonical else None
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    downloads = []
    for link in soup.find_all("a", href=True):
        href = resolve_link(link["href"])
        label = link.get_text(" ", strip=True)
        if not href:
            continue
        if re.search(
            r"\.pdf(?:[?#]|$)|manual|download|매뉴얼|설명서|다운로드", href + " " + label, re.I
        ) or link.has_attr("download"):
            item = {
                "label": label,
                "url": href,
                "kind": "manual"
                if re.search(r"manual|매뉴얼|설명서|\.pdf", href + " " + label, re.I)
                else "download",
            }
            if item not in downloads:
                downloads.append(item)
    for node in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
        node.decompose()
    for node in soup.select('[role="navigation"], [role="banner"], [role="contentinfo"]'):
        node.decompose()
    tables = []
    for table in soup.find_all("table"):
        rows = [
            [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
            for row in table.find_all("tr")
        ]
        tables.append({"rows": [row for row in rows if row]})
    root = soup.find("main") or soup.find("article") or soup.body or soup
    text = "\n".join(line.strip() for line in root.get_text("\n").splitlines() if line.strip())
    cap = max(1000, min(int(max_chars), 60000))
    return {
        "title": title,
        "text": text[:cap],
        "truncated": len(text) > cap,
        "tables": tables[:100],
        "tables_truncated": len(tables) > 100,
        "downloads": downloads[:100],
        "downloads_truncated": len(downloads) > 100,
        "canonical_url": canonical_url,
        "link_errors": link_errors,
    }


def fetch_metadata(requested, result):
    return {
        "requested_url": requested,
        "final_url": (result.url or requested) if result else None,
        "status": result.status if result else None,
        "canonical_url": None,
        "checked_at": datetime.now(UTC).isoformat(),
        "read_method": "mcp",
        "claim_verification": "unverified",
    }
