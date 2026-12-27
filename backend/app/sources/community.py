"""Community post extraction (DCInside and generic fallback) for clean text and post images.

Reads public HTML only; never writes to the wiki. Extracts post body text without gallery
chrome/sidebars and extracts ordered post-body image URLs while skipping loading placeholders,
emoticons/dccons, and site UI graphics.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import CData, Comment, Declaration, Doctype, ProcessingInstruction

MAX_POST_IMAGES = 20

_DCINSIDE_HOSTS = ("dcinside.com",)
_DCINSIDE_VIEW_PATH = re.compile(
    r"^/(?:(?:mgallery|mini)/)?board/(?:view/?$|[^/]+/\d+)",
    re.IGNORECASE,
)
_IMAGE_EXT = re.compile(r"\.(?:jpe?g|png|gif|webp|bmp)(?:$|[?#])", re.IGNORECASE)
_LAZY_URL_ATTRS = ("data-original", "data-src", "data-lazy-src", "data-url", "src")
_DCINSIDE_SKIP_SUBSTRINGS = (
    "gallview_loading",
    "nstatic.dcinside.com",
    "dccon.php",
    "dcinside.co.kr/dccon",
    "/emoticon",
    "og_img",
    "loading_ori",
)
_GENERIC_SKIP_TOKENS = (
    "logo",
    "icon",
    "avatar",
    "profile",
    "emoji",
    "emoticon",
    "dccon",
    "badge",
    "banner",
    "pixel",
    "placeholder",
    "spinner",
    "loading",
    "spacer",
    "blank",
)
_CHROME_TOKENS = frozenset(
    {
        "nav",
        "navbar",
        "footer",
        "header",
        "menu",
        "breadcrumb",
        "sidebar",
        "site-footer",
        "site-header",
        "comment",
        "comments",
        "ad",
        "ads",
        "banner",
        "og-div",
        "img_comment",
        "writing_view_box_ad",
    }
)
_DCINSIDE_NOISE_SELECTORS = (
    "script, style, noscript, svg, iframe, "
    ".og-div, .img_comment, .writing_view_box_ad, .ad_box, .btn_recommend_box, "
    ".dccon_box, .written_dccon"
)
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "blockquote",
        "pre",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
    }
)


def _host(url: str) -> str:
    try:
        return (urlsplit(url or "").hostname or "").casefold()
    except ValueError:
        return ""


def is_dcinside_url(url: str) -> bool:
    """Return True for DCInside post-view URLs (main, minor, mini, mobile galleries)."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    host = (parts.hostname or "").casefold()
    if not any(host == domain or host.endswith("." + domain) for domain in _DCINSIDE_HOSTS):
        return False
    return bool(_DCINSIDE_VIEW_PATH.match(parts.path or ""))


def _resolve_public_url(base: str, raw: str | None) -> str | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    lowered = text.casefold()
    if lowered.startswith(("data:", "javascript:", "blob:", "about:", "mailto:")):
        return None
    try:
        absolute = urljoin(base, text)
        parts = urlsplit(absolute)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.casefold()
    if scheme not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username or parts.password or "@" in parts.netloc:
        return None
    netloc = parts.hostname.casefold()
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def _class_blob(node: Tag) -> str:
    classes = node.get("class")
    if isinstance(classes, list):
        cls = " ".join(str(item) for item in classes)
    else:
        cls = str(classes or "")
    ident = str(node.get("id") or "")
    return f"{cls} {ident}".casefold()


def _in_chrome(node: Tag, stop_at: Tag | None = None) -> bool:
    current = node.parent
    while current is not None and current is not stop_at and isinstance(current, Tag):
        if current.name in {"header", "footer", "nav", "aside"}:
            return True
        tokens = set(_class_blob(current).replace("_", "-").split())
        if tokens & _CHROME_TOKENS:
            return True
        current = current.parent
    return False


def _is_dcinside_noise_image(img: Tag, url: str) -> bool:
    lowered = url.casefold()
    if lowered.split("?", 1)[0].endswith(".svg"):
        return True
    if any(marker in lowered for marker in _DCINSIDE_SKIP_SUBSTRINGS):
        return True
    blob = _class_blob(img)
    if any(word in blob for word in ("dccon", "emoticon", "og-img", "icon", "badge")):
        return True
    if img.find_parent(class_=re.compile(r"dccon|og-div|img_comment|ad_box", re.IGNORECASE)):
        return True
    return False


def _pick_image_url(img: Tag, base_url: str, *, dcinside: bool = False) -> str | None:
    """Choose the best image URL on an <img> tag, preferring lazy-load originals over placeholders."""
    fallback = None
    for attr in _LAZY_URL_ATTRS:
        raw = img.get(attr)
        if not raw:
            continue
        resolved = _resolve_public_url(base_url, str(raw))
        if not resolved:
            continue
        lowered = resolved.casefold()
        if lowered.split("?", 1)[0].endswith(".svg"):
            continue
        if dcinside and any(marker in lowered for marker in _DCINSIDE_SKIP_SUBSTRINGS):
            continue
        if any(marker in lowered for marker in ("loading", "placeholder", "spacer", "blank.gif")):
            fallback = fallback or resolved
            continue
        return resolved
    return fallback


def _extract_dcinside_images(
    soup: BeautifulSoup, body: Tag, page_url: str, max_images: int
) -> tuple[list[dict], int]:
    """Extract ordered post-body images from DCInside, falling back to attached image links."""
    seen: set[str] = set()
    images: list[dict] = []

    for img in body.find_all("img"):
        resolved = _pick_image_url(img, page_url, dcinside=True)
        if not resolved or resolved in seen or _is_dcinside_noise_image(img, resolved):
            continue
        seen.add(resolved)
        alt = " ".join(str(img.get("alt") or img.get("title") or "").split())[:200]
        # DCInside often puts an opaque 90+ hex hash in alt; omit meaningless hashes.
        if re.fullmatch(r"[0-9a-f]{32,}", alt, re.IGNORECASE):
            alt = ""
        images.append({"image_url": resolved, "alt": alt, "source_page_url": page_url})

    if not images:
        for anchor in soup.select(".appending_file_box a[href], .appending_file a[href]"):
            resolved = _resolve_public_url(page_url, anchor.get("href"))
            if not resolved or resolved in seen:
                continue
            label = " ".join(anchor.get_text(" ", strip=True).split())
            f_no = parse_qs(urlsplit(resolved).query).get("f_no", [""])[0]
            if not (
                _IMAGE_EXT.search(f_no) or _IMAGE_EXT.search(label) or _IMAGE_EXT.search(resolved)
            ):
                continue
            seen.add(resolved)
            images.append({"image_url": resolved, "alt": label[:200], "source_page_url": page_url})

    total = len(images)
    cap = max(1, min(int(max_images), MAX_POST_IMAGES))
    return images[:cap], total


def _clean_body_text(node: Tag, max_chars: int) -> tuple[str, bool]:
    """Extract readable body text preserving paragraph/line breaks and inline spacing."""
    fragment = BeautifulSoup(str(node), "html.parser")
    for noise in fragment.select(_DCINSIDE_NOISE_SELECTORS):
        noise.decompose()

    parts: list[str] = []

    def emit_newline() -> None:
        if parts and not parts[-1].endswith("\n"):
            parts.append("\n")

    def walk(el) -> None:
        if isinstance(el, (Comment, Declaration, Doctype, ProcessingInstruction, CData)):
            return
        if isinstance(el, NavigableString):
            text = re.sub(r"[ \t\r\f\v]+", " ", str(el))
            text = text.replace("\n", " ")
            if text.strip():
                parts.append(text)
            elif text and parts and not parts[-1].endswith(("\n", " ")):
                parts.append(" ")
            return
        if not isinstance(el, Tag):
            return
        if el.name in {"script", "style", "noscript", "template", "svg"}:
            return
        if el.name == "br":
            parts.append("\n")
            return
        is_block = el.name in _BLOCK_TAGS
        if is_block:
            emit_newline()
        for child in el.children:
            walk(child)
        if is_block:
            emit_newline()

    walk(fragment)
    raw = "".join(parts)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in raw.splitlines()]
    normalized = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(normalized) > max_chars:
        return normalized[:max_chars].rstrip(), True
    return normalized, False


def _dcinside_gallery_id(url: str) -> str:
    parts = urlsplit(url)
    query_id = parse_qs(parts.query).get("id", [""])[0].strip()
    if query_id:
        return query_id
    match = re.match(r"^/board/([^/]+)/\d+", parts.path or "", re.IGNORECASE)
    return match.group(1) if match else ""


def extract_dcinside_post(
    html: str,
    url: str,
    *,
    max_chars: int = 30000,
    max_images: int = MAX_POST_IMAGES,
    soup: BeautifulSoup | None = None,
) -> dict | None:
    """Extract structured post metadata, clean body text and ordered images from a DCInside post.
    A caller that already parsed html can pass soup; it is only read.
    """
    if not html or not is_dcinside_url(url):
        return None
    if soup is None:
        soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one(".write_div") or soup.select_one(".thum-txtin")
    if body is None:
        return None

    title_el = soup.select_one(".title_subject") or soup.select_one(".gallview-tit-box .tit")
    post_title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
    if not post_title:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            post_title = str(og_title["content"]).strip()
    if not post_title and soup.title:
        post_title = " ".join(soup.title.get_text(" ", strip=True).split())

    writer_el = soup.select_one(".gall_writer")
    author = ""
    if writer_el is not None:
        author = str(writer_el.get("data-nick") or "").strip()
        if not author:
            author = " ".join(writer_el.get_text(" ", strip=True).split())
    else:
        mobile_nick = soup.select_one(".ginfo2 li")
        if mobile_nick is not None:
            author = " ".join(mobile_nick.get_text(" ", strip=True).split())

    date_el = soup.select_one(".gall_date")
    published_at = ""
    if date_el is not None:
        published_at = str(date_el.get("title") or "").strip() or " ".join(
            date_el.get_text(" ", strip=True).split()
        )
    else:
        mobile_info = soup.select(".ginfo2 li")
        if len(mobile_info) >= 2:
            published_at = " ".join(mobile_info[1].get_text(" ", strip=True).split())

    gallery_id = _dcinside_gallery_id(url)
    gallery_el = soup.select_one(".page_head h2 a")
    gallery_name = " ".join(gallery_el.get_text(" ", strip=True).split()) if gallery_el else ""

    images, images_total = _extract_dcinside_images(soup, body, url, max_images)
    text, truncated = _clean_body_text(body, max_chars)

    return {
        "site": "dcinside",
        "post_title": post_title[:500],
        "author": author[:200],
        "published_at": published_at[:100],
        "gallery": gallery_name or gallery_id,
        "gallery_id": gallery_id,
        "text": text,
        "truncated": truncated,
        "images": images,
        "image_count": images_total,
    }


def _is_generic_noise_image(img: Tag, url: str) -> bool:
    path_name = urlsplit(url).path.rsplit("/", 1)[-1].casefold()
    blob = f"{path_name} {_class_blob(img)}"
    for token in _GENERIC_SKIP_TOKENS:
        if re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?:[0-9]+)?(?![a-z0-9])", blob):
            return True
    width = str(img.get("width") or "").strip()
    height = str(img.get("height") or "").strip()
    if (width.isdigit() and int(width) <= 48) or (height.isdigit() and int(height) <= 48):
        return True
    return False


def extract_post_images(
    html: str,
    url: str,
    *,
    max_images: int = MAX_POST_IMAGES,
    soup: BeautifulSoup | None = None,
) -> list[dict]:
    """Extract ordered body images from a DCInside post or a generic article/community page.
    A caller that already parsed html can pass soup; it is only read.
    """
    cap = max(1, min(int(max_images), MAX_POST_IMAGES))
    dc_post = extract_dcinside_post(html, url, max_chars=2000, max_images=cap, soup=soup)
    if dc_post is not None:
        return dc_post["images"]

    if soup is None:
        soup = BeautifulSoup(html or "", "html.parser")
    root = (
        soup.find("article")
        or soup.find("main")
        or soup.select_one(
            ".post-content, .entry-content, .article-body, .board-content, .view_content"
        )
        or soup.body
        or soup
    )
    seen: set[str] = set()
    images: list[dict] = []
    for img in root.find_all("img"):
        if _in_chrome(img, stop_at=root):
            continue
        resolved = _pick_image_url(img, url, dcinside=False)
        if not resolved or resolved in seen or _is_generic_noise_image(img, resolved):
            continue
        seen.add(resolved)
        alt = " ".join(str(img.get("alt") or img.get("title") or "").split())[:200]
        images.append({"image_url": resolved, "alt": alt, "source_page_url": url})
        if len(images) >= cap:
            break
    return images


def fetch_post_images(
    url: str, *, max_images: int = MAX_POST_IMAGES
) -> tuple[list[dict], dict | None]:
    """Fetch a public post URL (via the shared source cache) and extract ordered body images.

    The second value is the structured failure when the page could not be read.
    """
    from app.integrations.http import FetchError
    from app.sources.cache import cached_fetch
    from app.sources.errors import challenge_failure, fetch_failure, http_failure

    try:
        result = cached_fetch(url)
    except FetchError as exc:
        return [], fetch_failure(url, exc)
    if not 200 <= result.status < 300:
        return [], http_failure(result.url or url, result.status, result)
    blocked = challenge_failure(result.url or url, result.status, result.text, result.headers)
    if blocked:
        return [], blocked
    return extract_post_images(result.text, result.url or url, max_images=max_images), None
