"""디시 글 이미지 — 실제 이미지 URL 선택, 첨부 파일명 매칭, 다운로드."""

from __future__ import annotations

import base64
from urllib.parse import parse_qs, urlparse

from app.content.images import detect_image_mime
from app.core.config import settings
from app.integrations.dcinside.client import DcClient
from app.integrations.dcinside.errors import DcFetchError
from app.integrations.dcinside.models import DcImage

LOADING_MARKERS = ("gallview_loading", "loading_ori.gif", "loading_btntype")
# 디시 이미지 CDN 호스트 (dcimg1~9.dcinside.co.kr, image.dcinside.com 등)
_IMAGE_HOST_SUFFIXES = (".dcinside.co.kr", ".dcinside.com")


def _is_dc_image_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host.endswith(suffix) for suffix in _IMAGE_HOST_SUFFIXES)


def resolve_image_url(src: str | None, data_original: str | None) -> str | None:
    """img 태그 속성에서 디시 CDN의 실제 이미지 URL을 고른다 (로딩 플레이스홀더 제외)."""
    for candidate in (data_original, src):
        if not candidate or any(marker in candidate for marker in LOADING_MARKERS):
            continue
        if ("dcimg" in candidate or "viewimage.php" in candidate) and _is_dc_image_host(candidate):
            return candidate
    return None


def _image_key(url: str) -> str | None:
    """이미지·첨부 URL의 no 쿼리 값으로 매칭용 키를 만든다."""
    no_values = parse_qs(urlparse(url).query).get("no")
    return no_values[0][:32] if no_values else None


def match_attachment_filenames(images: list[DcImage], attachments: list[tuple[str, str]]) -> None:
    """첨부파일 이름을 이미지 목록의 filename에 채운다 (개수가 같으면 순서대로, 아니면 no 키로)."""
    if len(attachments) == len(images):
        for image, (_, filename) in zip(images, attachments, strict=True):
            image.filename = filename
        return

    by_key = {key: filename for url, filename in attachments if (key := _image_key(url))}
    for image in images:
        if (key := _image_key(image.url)) and key in by_key:
            image.filename = by_key[key]


def download_images(images: list[DcImage], client: DcClient) -> tuple[list[dict], list[str]]:
    """이미지를 받아 AI 전송용 {order, mime, base64, filename, alt} 목록과 경고 목록을 반환한다."""
    downloaded: list[dict] = []
    warnings: list[str] = []
    limit = settings.DC_MAX_IMAGES

    for image in images[:limit]:
        try:
            response = client.get_image(image.url)
        except DcFetchError as exc:
            warnings.append(f"이미지 {image.order} 다운로드 실패: {exc}")
            continue
        mime = detect_image_mime(response.content)
        if mime is None:
            warnings.append(f"이미지 {image.order}은 지원하지 않는 형식이라 건너뜀")
            continue
        downloaded.append(
            {
                "order": image.order,
                "mime": mime,
                "base64": base64.b64encode(response.content).decode("ascii"),
                "filename": image.filename or f"dc_image_{image.order + 1}.jpg",
                "alt": image.alt,
            }
        )

    if len(images) > limit:
        warnings.append(f"이미지 {len(images)}장 중 {limit}장만 AI에 전달합니다.")
    return downloaded, warnings
