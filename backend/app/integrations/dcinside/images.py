"""Select real DC image URLs and match attachment filenames."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from app.integrations.dcinside.models import DcImage

LOADING_MARKERS = ("gallview_loading", "loading_ori.gif", "loading_btntype")
# DC image CDN hosts, such as dcimg1 through dcimg9.dcinside.co.kr and image.dcinside.com.
_IMAGE_HOST_SUFFIXES = (".dcinside.co.kr", ".dcinside.com")


def _is_dc_image_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host.endswith(suffix) for suffix in _IMAGE_HOST_SUFFIXES)


def resolve_image_url(src: str | None, data_original: str | None) -> str | None:
    """Select a real DC CDN image URL from img attributes, excluding loading placeholders."""
    for candidate in (data_original, src):
        if not candidate or any(marker in candidate for marker in LOADING_MARKERS):
            continue
        if ("dcimg" in candidate or "viewimage.php" in candidate) and _is_dc_image_host(candidate):
            return candidate
    return None


def _image_key(url: str) -> str | None:
    """Derive a matching key from the URL's no query parameter."""
    no_values = parse_qs(urlparse(url).query).get("no")
    return no_values[0][:32] if no_values else None


def match_attachment_filenames(images: list[DcImage], attachments: list[tuple[str, str]]) -> None:
    """Fill image filenames from attachments by order when counts match, otherwise by no key."""
    if len(attachments) == len(images):
        for image, (_, filename) in zip(images, attachments, strict=True):
            image.filename = filename
        return

    by_key = {key: filename for url, filename in attachments if (key := _image_key(url))}
    for image in images:
        if (key := _image_key(image.url)) and key in by_key:
            image.filename = by_key[key]
