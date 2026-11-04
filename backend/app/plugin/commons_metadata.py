"""Commons item metadata through Action API; no page-footer licence inheritance."""

import json
import re
from urllib.parse import unquote, urlencode, urlparse

from bs4 import BeautifulSoup

from app.integrations.http import FetchError, build_public_session, fetch


def inspect_commons(record, *, fetcher=fetch):
    from app.plugin.image_rights import _commons_license, _commons_original

    pending = {"rights_status": "needs_review", "rights_evidence": ""}
    title = unquote(urlparse(record["source_page_url"]).path).removeprefix("/wiki/")
    query = urlencode(
        {
            "action": "query",
            "format": "json",
            "titles": title,
            "prop": "imageinfo|categories",
            "iiprop": "url|sha1|extmetadata|timestamp",
            "cllimit": "500",
        }
    )
    url = "https://commons.wikimedia.org/w/api.php?" + query
    try:
        with build_public_session() as session:
            response = fetcher(url, session=session, max_bytes=2 * 1024 * 1024)
        if response.status != 200 or urlparse(response.url).hostname != "commons.wikimedia.org":
            return pending
        data = json.loads(response.text)
    except json.JSONDecodeError:
        return None  # Existing HTML-only integration remains available.
    except FetchError:
        return pending
    pages = data.get("query", {}).get("pages", {})
    if len(pages) != 1:
        return pending
    page = next(iter(pages.values()))
    info = (page.get("imageinfo") or [{}])[0]
    if "missing" in page or not info.get("sha1") or info.get("filehidden"):
        return pending
    target = _commons_original(record.get("image_url") or "")
    if not target or _commons_original(info.get("url") or "") != target:
        return pending
    meta = info.get("extmetadata") or {}

    def value(key):
        item = meta.get(key) or {}
        text = str(item.get("value") or "")
        return (
            BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
            if "<" in text
            else text.strip()
        )

    categories = " ".join(row.get("title", "") for row in page.get("categories", []))
    review = value("LicenseReview") + " " + categories
    all_text = json.dumps(meta) + " " + categories
    if re.search(
        r"review needed|review pending|unreviewed|review failed|no permission|by-nc|by-nd|non.?commercial|no derivatives",
        all_text,
        re.I,
    ):
        return pending
    if re.search(r"flickr|external source", value("Credit") + categories, re.I) and not re.search(
        r"review (?:passed|confirmed)|reviewed", review, re.I
    ):
        return pending
    license_url = _commons_license(value("LicenseUrl"))
    if not license_url or license_url != _commons_license(record.get("license_url") or ""):
        return pending
    if value("Artist").casefold() != str(record.get("rights_holder") or "").casefold():
        return pending
    if "/licenses/" in license_url:
        code = license_url.split("/licenses/", 1)[1].strip("/").replace("/", " ").upper()
        expected = "CC " + code
        if (
            record.get("reuse_basis_type") != "creative_commons"
            or str(record.get("license_name") or "").upper() != expected
            or value("LicenseShortName").upper() != expected
            or not record.get("attribution_text")
        ):
            return pending
    elif record.get("reuse_basis_type") != "public_domain" or not re.search(
        r"CC0|public domain", value("LicenseShortName"), re.I
    ):
        return pending
    metadata = {
        "original_url": info["url"],
        "sha1": info["sha1"],
        "author": value("Artist"),
        "license": value("LicenseShortName"),
        "license_url": license_url,
        "attribution_required": value("AttributionRequired"),
        "review": review,
        "source": value("Credit"),
        "timestamp": info.get("timestamp"),
    }
    return {
        "rights_status": "verified",
        "rights_evidence": json.dumps(metadata, ensure_ascii=False),
        "commons_metadata": metadata,
    }
