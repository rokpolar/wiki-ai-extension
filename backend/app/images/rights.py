"""Check reuse evidence against image-specific source statements; attribution is not
permission. Do not accept caller rights_status/confirmed verdicts or automatically approve
ambiguous scope, NC restrictions or fair use.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from app.images.extract import (
    _SRCSET_ATTRS,
    _URL_ATTRS,
    _in_footer,
    _is_chrome,
    _srcset_urls,
    accept_url,
)
from app.integrations.http import FetchError, build_public_session
from app.integrations.source_fetch import fetch_page as fetch
from app.integrations.source_fetch import is_challenge_response

_SHARED_SCOPE = re.compile(
    r"\b(?:all|both|every|these)\b.{0,30}\b(?:photos?|images?|pictures?)\b"
    r"|(?:모든|전체|두)\s*(?:사진|이미지)",
    re.I,
)
BASIS_TYPES = frozenset(
    {
        "creative_commons",
        "public_domain",
        "manufacturer_media_kit",
        "explicit_permission",
        "product_source",
        "user_approved",
        "user_owned",
        "unknown",
    }
)


def _commons_file_page(url: str) -> bool:
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return None
    return (
        parsed.scheme == "https"
        and parsed.hostname == "commons.wikimedia.org"
        and port in (None, 443)
        and not parsed.username
        and not parsed.password
        and unquote(parsed.path).startswith("/wiki/File:")
    )


def _commons_original(url: str):
    """Only full-size Commons upload paths; never thumbnails or filename-only matches."""
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return None
    path = unquote(parsed.path)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "upload.wikimedia.org"
        or port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.fragment
        or any(
            key not in {"utm_source", "utm_campaign", "utm_content"}
            for key, _ in parse_qsl(parsed.query)
        )
        or not re.fullmatch(r"/wikipedia/commons/([0-9a-f])/\1[0-9a-f]/[^/]+", path)
    ):
        return None
    return path


def _commons_license(url: str):
    """Canonicalize only known CC deed URLs, including observed deed.en variants."""
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname != "creativecommons.org"
        or port not in (None, 80 if parsed.scheme == "http" else 443)
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        return None
    match = re.fullmatch(
        r"(/publicdomain/(?:zero|mark)/1\.0|/licenses/(?:by|by-sa|by-nd)/4\.0)"
        r"(?:/deed(?:\.[A-Za-z-]+)?)?/?",
        parsed.path,
    )
    return "https://creativecommons.org" + match[1] if match else None


def _commons_rights(record: dict, source_url: str, soup):
    """Use MediaWiki's item-scoped metadata, not a whole-page/footer grant.

    Commons places the author and licence in separate sections from #file. This
    explicit path is unavailable to generic sites and never widens their scope.
    """
    pending = {"rights_status": "needs_review", "rights_evidence": ""}
    if not (_commons_file_page(record["source_page_url"]) and _commons_file_page(source_url)):
        return pending
    if re.search(
        r"license review (?:needed|pending|failed)|unreviewed|permission pending",
        soup.get_text(" ", strip=True),
        re.I,
    ):
        return pending
    target = _commons_original(record["image_url"])
    original = soup.select_one("#file.fullImageLink")
    content = soup.select_one("#mw-content-text")
    if not target or original is None or content is None:
        return pending
    if not any(
        _commons_original(urljoin(source_url, a.get("href", ""))) == target
        for a in original.find_all("a", href=True, recursive=False)
    ):
        return pending

    def in_footer(node):
        return any(
            parent.name == "footer"
            or parent.get("id") == "footer"
            or parent.get("role") == "contentinfo"
            or "printfooter" in parent.get("class", [])
            for parent in (node, *node.parents)
            if getattr(parent, "attrs", None) is not None
        )

    if in_footer(original) or content not in original.parents:
        return pending
    author_label = content.select_one("#fileinfotpl_aut")
    author = author_label.find_next_sibling("td") if author_label else None
    licences = content.select(".licensetpl")
    if author is None or not licences or in_footer(author):
        return pending

    def normalized(value):
        return " ".join(value.split()).casefold()

    holder = normalized(record.get("rights_holder", ""))
    author_names = [author.get_text(" ", strip=True)]
    author_names.extend(a.get_text(" ", strip=True) for a in author.find_all("a"))
    if not holder or holder not in {normalized(name) for name in author_names}:
        return pending
    text = " ".join(block.get_text(" ", strip=True) for block in licences)
    links = [
        urljoin(source_url, a.get("href", ""))
        for block in licences
        for a in block.find_all("a", href=True)
    ]
    if any(in_footer(block) or block.find("footer") for block in licences):
        return pending
    if re.search(
        r"by-nc|by-nd|no derivatives|non.?commercial|비상업|not licensed|재사용 금지",
        text
        + " "
        + " ".join(links)
        + " "
        + record.get("license_name", "")
        + " "
        + record.get("license_url", ""),
        re.I,
    ):
        return pending
    declared = _commons_license(record.get("license_url", ""))
    if not declared or declared not in {_commons_license(link) for link in links}:
        return pending
    kind = record.get("reuse_basis_type")
    verified = False
    if kind == "public_domain" and "/publicdomain/" in declared:
        verified = bool(re.search(r"public domain|CC0|퍼블릭 도메인", text, re.I)) and bool(
            re.search(r"public domain|CC0|퍼블릭 도메인", record.get("license_name", ""), re.I)
        )
    elif kind == "creative_commons" and "/licenses/" in declared:
        code = declared.split("/licenses/", 1)[1].split("/", 1)[0]
        expected = f"CC {code.upper()} 4.0"
        verified = (
            record.get("license_name", "").upper() == expected
            and bool(record.get("attribution_text", "").strip())
            and expected.casefold() in text.casefold()
        )
    if not verified:
        return pending
    evidence = f"Commons original: {target}; Author: {author.get_text(' ', strip=True)}; " + text
    return {"rights_status": "verified", "rights_evidence": evidence}


def _image_urls(element, source_url: str) -> set:
    """Every URL an element offers, resolved as the candidate extractor resolves them."""
    values = [element.get(key) for key in (*_URL_ATTRS, "href")]
    for attr in _SRCSET_ATTRS:
        values.extend(_srcset_urls(element.get(attr)))
    return {url for url in (accept_url(source_url, value) for value in values) if url}


def _foreign_images(block, target: str, source_url: str) -> tuple[list, bool]:
    images = block.find_all("img")
    foreign = [image for image in images if target not in _image_urls(image, source_url)]
    return foreign, len(foreign) < len(images)


def _shared_grant(block):
    """A caption that states it covers the whole figure may cover each image in it."""
    caption = block.find("figcaption", recursive=False) if block.name == "figure" else None
    if caption is None or block.find("figure"):
        return None
    return caption if _SHARED_SCOPE.search(caption.get_text(" ", strip=True)) else None


def evaluate_document(record: dict, soup, source_url: str) -> dict:
    """Evaluate image-specific reuse rights in an already fetched document. Do not apply a
    page-wide footer license to a particular photo.
    """
    pending = {"rights_status": "needs_review", "rights_evidence": ""}
    kind = record.get("reuse_basis_type", "unknown")
    if kind not in BASIS_TYPES:
        raise ValueError("지원하지 않는 reuse_basis_type입니다.")
    if kind in {"product_source", "user_approved"}:
        source = record.get("source_page_url") or record.get("image_url") or ""
        return {
            "rights_status": "attributed",
            "rights_evidence": f"출처 표기 ({source})" if source else "출처 표기",
        }
    if kind in {"unknown", "user_owned"}:
        return pending
    if _commons_file_page(record.get("source_page_url", "")):
        return _commons_rights(record, source_url, soup)
    target = accept_url(source_url, record.get("image_url")) or ""
    if not target:
        return pending
    for link in soup.find_all(["a", "img", "source"]):
        if target not in _image_urls(link, source_url) or _in_footer(link):
            continue
        block = link
        for _ in range(6):
            if block is None or block.name in {"body", "html", "[document]"} or _is_chrome(block):
                break
            # Never widen an image's grant to sibling cards or a site's footer.
            if block.find("footer") or len(block.find_all("article")) > 1:
                break
            # One unit may pair the target with a thumbnail; a further image is a neighbor.
            foreign, owned = _foreign_images(block, target, source_url)
            scope = block
            if len(foreign) > (0 if owned else 1):
                scope = _shared_grant(block)
                if scope is None:
                    break
            text = " ".join(scope.get_text(" ", strip=True).split())
            if len(text) > 5000:
                break
            holder = record.get("rights_holder") or ""
            license_url = record.get("license_url", "").rstrip("/")
            urls = {urljoin(source_url, a.get("href", "")).rstrip("/") for a in scope.find_all("a")}
            verified = False
            # Do not let a different basis label or a clipped quote bypass NC/restrictions.
            if re.search(
                r"by-nc|by-nd|no derivatives|non.?commercial|비상업|not licensed|재사용 금지",
                text + " " + record.get("license_name", "") + " " + license_url,
                re.I,
            ):
                break
            if holder.casefold() in text.casefold():
                if kind == "creative_commons":
                    parsed = urlparse(license_url)
                    match = re.fullmatch(r"/licenses/(by|by-sa|by-nd)/4.0", parsed.path)
                    if (
                        parsed.scheme == "https"
                        and parsed.hostname == "creativecommons.org"
                        and match
                    ):
                        expected = f"CC {match[1].upper()} 4.0"
                        verified = (
                            record.get("license_name", "").upper() == expected
                            and expected.casefold() in text.casefold()
                            and license_url in urls
                            and bool(record.get("attribution_text", "").strip())
                        )
                elif kind == "public_domain":
                    verified = (
                        license_url in urls
                        and license_url
                        in {
                            "https://creativecommons.org/publicdomain/zero/1.0",
                            "https://creativecommons.org/publicdomain/mark/1.0",
                        }
                        and bool(re.search(r"public domain|CC0|퍼블릭 도메인", text, re.I))
                        and bool(
                            re.search(
                                r"public domain|CC0|퍼블릭 도메인",
                                record.get("license_name", ""),
                                re.I,
                            )
                        )
                    )
                elif kind in {"manufacturer_media_kit", "explicit_permission"}:
                    statement = " ".join(record["reuse_basis"].split())
                    # Exact published grant, scoped to the identified image and wiki use.
                    verified = (
                        len(statement) >= 30
                        and statement in text
                        and bool(re.search(r"SFFWiki|wiki|위키", statement, re.I))
                        and bool(
                            re.search(
                                r"may (?:reuse|republish|redistribute)|reuse permitted|재사용 허용|재배포 허용",
                                statement,
                                re.I,
                            )
                        )
                        and not re.search(
                            r"non.?commercial|no derivatives|not permitted|no permission|do not|금지|불가",
                            text,
                            re.I,
                        )
                    )
            if verified:
                return {"rights_status": "verified", "rights_evidence": text}
            block = block.parent
    return pending


def assess_rights(record: dict) -> dict:
    """Check license/rights-holder evidence in a small image-specific source block. Do not
    apply footer licenses to third-party photos. Manufacturer or separate permission needs
    explicit Wiki redistribution terms for that image. A caller assertion about an external
    URL does not establish user ownership.
    """
    pending = {"rights_status": "needs_review", "rights_evidence": ""}
    kind = record.get("reuse_basis_type", "unknown")
    if kind not in BASIS_TYPES:
        raise ValueError("지원하지 않는 reuse_basis_type입니다.")
    if kind in {"product_source", "user_approved"}:
        source = record.get("source_page_url") or record.get("image_url") or ""
        return {
            "rights_status": "attributed",
            "rights_evidence": f"출처 표기 ({source})" if source else "출처 표기",
        }
    if kind in {"unknown", "user_owned"}:
        return pending
    if _commons_file_page(record.get("source_page_url", "")):
        from app.images.commons_metadata import inspect_commons

        api_result = inspect_commons(record, fetcher=fetch)
        if api_result is not None:
            return api_result
    try:
        with build_public_session() as session:
            source = fetch(record["source_page_url"], session=session, max_bytes=2 * 1024 * 1024)
    except FetchError:
        return pending
    if source.status != 200 or is_challenge_response(source):
        return pending
    soup = BeautifulSoup(source.text, "html.parser")
    for element in soup(["script", "style"]):
        element.decompose()
    return evaluate_document(record, soup, source.url)
