import base64
from urllib.parse import parse_qs, urlparse

import requests

from app.content.images import detect_image_mime
from app.core.config import settings
from app.integrations.dcinside.fetcher import DEFAULT_HEADERS
from app.integrations.dcinside.models import DcImage

LOADING_MARKERS = ("gallview_loading", "loading_ori.gif", "loading_btntype")


def resolve_image_url(src: str | None, data_original: str | None) -> str | None:
    """img 태그 속성에서 실제 디시 이미지 URL을 골라 반환합니다."""
    for candidate in (data_original, src):
        if not candidate:
            continue
        if any(marker in candidate for marker in LOADING_MARKERS):
            continue
        if "dcimg" in candidate or "viewimage.php" in candidate:
            return candidate
    return None


def _image_key(url: str) -> str | None:
    """이미지·첨부 URL의 no 쿼리 값으로 매칭용 키를 추출합니다."""
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    no_values = query.get("no")
    if no_values:
        return no_values[0][:32]
    return None


def match_attachment_filenames(images: list[DcImage], attachments: list[tuple[str, str]]) -> None:
    """첨부파일 이름을 DcImage 목록의 filename 필드에 맞춥니다."""
    attachment_names = [filename for _, filename in attachments]

    if len(attachment_names) == len(images):
        for image, filename in zip(images, attachment_names, strict=False):
            image.filename = filename
        return

    by_key: dict[str, str] = {}
    for download_url, filename in attachments:
        key = _image_key(download_url)
        if key:
            by_key[key[:32]] = filename

    for image in images:
        key = _image_key(image.url)
        if key and key[:32] in by_key:
            image.filename = by_key[key[:32]]


def download_images(images: list[DcImage]) -> tuple[list[dict], list[str]]:
    """디시 이미지를 다운로드해 base64·MIME 메타 dict 목록으로 반환합니다."""
    downloaded: list[dict] = []
    warnings: list[str] = []
    limit = settings.DC_MAX_IMAGES

    for image in images[:limit]:
        try:
            response = requests.get(
                image.url,
                headers=DEFAULT_HEADERS,
                timeout=settings.DC_FETCH_TIMEOUT,
            )
            response.raise_for_status()
            content = response.content
        except requests.RequestException as exc:
            warnings.append(f"이미지 {image.order} 다운로드 실패: {exc}")
            continue

        if len(content) > settings.DC_MAX_IMAGE_BYTES:
            warnings.append(f"이미지 {image.order} 크기 초과로 건너뜀")
            continue

        downloaded.append(
            {
                "order": image.order,
                "mime": detect_image_mime(content, response.headers.get("Content-Type")),
                "base64": base64.b64encode(content).decode("utf-8"),
                "filename": image.filename or f"dc_image_{image.order + 1}.jpg",
                "alt": image.alt,
            }
        )

    if len(images) > limit:
        warnings.append(f"이미지 {len(images)}장 중 {limit}장만 AI에 전달합니다.")

    return downloaded, warnings
