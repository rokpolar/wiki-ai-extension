"""Decode image bytes with Pillow to check format, dimensions and corruption. Filter
signatures/extensions first; enforce byte/pixel limits before decoding pixels. Run verify(),
reopen and load(). Do not re-encode original bytes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from io import BytesIO
from typing import cast

from PIL import Image, UnidentifiedImageError

from app.wikitext.images import detect_image_mime

MAX_PIXELS = 50_000_000
MAX_FRAMES = 100
_EXIF_ORIENTATION = 0x0112
_SWAPPED_ORIENTATIONS = frozenset({5, 6, 7, 8})
_EXTENSIONS = {
    "image/png": {"png"},
    "image/jpeg": {"jpg", "jpeg", "jpe"},
    "image/gif": {"gif"},
    "image/webp": {"webp"},
}
_PIL_FORMATS = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
}
_DECODE_ERRORS = (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError)


@dataclass(frozen=True)
class ImageCheck:
    ok: bool
    mime: str | None
    width: int | None
    height: int | None
    error_code: str | None
    message: str
    result: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    aspect_ratio: float | None = None
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "mime": self.mime,
            "width": self.width,
            "height": self.height,
            "error_code": self.error_code,
            "message": self.message,
            "result": self.result,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "aspect_ratio": self.aspect_ratio,
            "warnings": list(self.warnings),
        }


def exif_swaps_axes(content: bytes) -> bool:
    """Whether a JPEG's EXIF orientation (5-8) displays it rotated by 90 or 270 degrees.

    inspect_image reports the stored pixel size. MediaWiki with $wgEnableAutoRotation reports
    the displayed size, so width and height trade places there while the bytes are identical.
    """
    if detect_image_mime(content) != "image/jpeg":
        return False
    try:
        with Image.open(BytesIO(content)) as image:
            return image.getexif().get(_EXIF_ORIENTATION) in _SWAPPED_ORIENTATIONS
    except Exception:  # noqa: BLE001 - broken EXIF only means no known rotation
        return False


def _aspect_ratio(width: int | None, height: int | None) -> float | None:
    if width is None or height is None or width <= 0 or height <= 0:
        return None
    return width / height


def _check(
    *,
    ok: bool,
    mime: str | None,
    width: int | None,
    height: int | None,
    error_code: str | None,
    message: str,
    result: str,
    digest: str,
    size_bytes: int,
    warnings: list[str] | None = None,
) -> ImageCheck:
    return ImageCheck(
        ok,
        mime,
        width,
        height,
        error_code,
        message,
        result,
        digest,
        size_bytes,
        _aspect_ratio(width, height),
        list(warnings or []),
    )


def _entirely_transparent(image: Image.Image) -> bool:
    """Detect an all-zero alpha channel or an image made entirely of the transparent color key."""
    if "A" in image.getbands():
        return image.getchannel("A").getextrema()[1] == 0
    transparency = image.info.get("transparency")
    if transparency is None:
        return False
    if image.mode == "P":
        histogram = image.histogram()
        if isinstance(transparency, int):
            if not 0 <= transparency < len(histogram):
                return False
            return sum(histogram) == histogram[transparency]
        if isinstance(transparency, (bytes, bytearray)):
            for index, count in enumerate(histogram):
                if count > 0 and (index >= len(transparency) or transparency[index] != 0):
                    return False
            return True
        return False
    extrema = image.getextrema()
    if isinstance(extrema, tuple) and extrema and isinstance(extrema[0], tuple):
        if any(low != high for low, high in cast(tuple[tuple[float, float], ...], extrema)):
            return False
        color = tuple(low for low, _high in cast(tuple[tuple[float, float], ...], extrema))
        return color == transparency
    low, high = extrema
    return low == high and low == transparency


def inspect_image(
    content: bytes,
    *,
    filename: str | None = None,
    max_bytes: int,
    max_pixels: int = MAX_PIXELS,
    representative: bool = False,
    min_long_edge: int = 600,
    min_short_edge: int = 300,
    max_aspect_ratio: float = 5.0,
) -> ImageCheck:
    """Verify that bytes decode as PNG, JPEG, GIF or WEBP."""
    size_bytes = len(content)
    digest = hashlib.sha256(content).hexdigest()

    def fail(
        code: str,
        message: str,
        result: str,
        mime: str | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> ImageCheck:
        return _check(
            ok=False,
            mime=mime,
            width=width,
            height=height,
            error_code=code,
            message=message,
            result=result,
            digest=digest,
            size_bytes=size_bytes,
        )

    if size_bytes > max_bytes:
        return fail(
            "file_too_large", f"이미지가 {max_bytes:,} bytes를 넘습니다.", "invalid_dimensions"
        )
    mime = detect_image_mime(content)
    if mime is None or mime not in _EXTENSIONS:
        return fail("invalid_image", "PNG, JPEG, GIF, WEBP 이미지가 아닙니다.", "invalid_format")
    if filename and "." in filename:
        extension = filename.rsplit(".", 1)[-1].casefold()
        known = {ext for values in _EXTENSIONS.values() for ext in values}
        if extension in known and extension not in _EXTENSIONS[mime]:
            return fail(
                "invalid_image",
                f"확장자 .{extension}와 실제 형식 {mime}이 다릅니다.",
                "invalid_format",
                mime,
            )

    return _decode(
        content,
        mime=mime,
        digest=digest,
        size_bytes=size_bytes,
        max_pixels=max_pixels,
        representative=representative,
        min_long_edge=min_long_edge,
        min_short_edge=min_short_edge,
        max_aspect_ratio=max_aspect_ratio,
        fail=fail,
    )


def _decode(
    content: bytes,
    *,
    mime: str,
    digest: str,
    size_bytes: int,
    max_pixels: int,
    representative: bool,
    min_long_edge: int,
    min_short_edge: int,
    max_aspect_ratio: float,
    fail,
) -> ImageCheck:
    width: int | None = None
    height: int | None = None
    try:
        with Image.open(BytesIO(content)) as image:
            pil_mime = _PIL_FORMATS.get(image.format or "")
            width, height = int(image.size[0]), int(image.size[1])
            frame_count = int(getattr(image, "n_frames", 1) or 0)

        if pil_mime != mime:
            return fail(
                "invalid_image",
                "PNG, JPEG, GIF, WEBP 이미지가 아닙니다.",
                "invalid_format",
                mime,
            )
        if width <= 0 or height <= 0 or frame_count < 1:
            return fail(
                "invalid_image",
                "이미지 구조가 손상되었거나 잘렸습니다.",
                "invalid_dimensions" if frame_count >= 1 else "file_corrupted",
                mime,
                width,
                height,
            )
        if (
            frame_count > MAX_FRAMES
            or width * height > max_pixels
            or width * height * frame_count > max_pixels
        ):
            return fail(
                "file_too_large",
                f"이미지가 {max_pixels:,} 픽셀을 넘습니다.",
                "invalid_dimensions",
                mime,
                width,
                height,
            )

        with Image.open(BytesIO(content)) as image:
            image.verify()

        with Image.open(BytesIO(content)) as image:
            total_pixels = 0
            visible = False
            for index in range(frame_count):
                if index:
                    image.seek(index)
                frame_width, frame_height = int(image.size[0]), int(image.size[1])
                if frame_width <= 0 or frame_height <= 0:
                    return fail(
                        "invalid_image",
                        "이미지 구조가 손상되었거나 잘렸습니다.",
                        "invalid_dimensions",
                        mime,
                        width,
                        height,
                    )
                frame_pixels = frame_width * frame_height
                if total_pixels + frame_pixels > max_pixels:
                    return fail(
                        "file_too_large",
                        f"이미지가 {max_pixels:,} 픽셀을 넘습니다.",
                        "invalid_dimensions",
                        mime,
                        width,
                        height,
                    )
                image.load()
                total_pixels += frame_pixels
                if representative and not visible:
                    visible = not _entirely_transparent(image)
    except Image.DecompressionBombError:
        return fail(
            "file_too_large",
            f"이미지가 {max_pixels:,} 픽셀을 넘습니다.",
            "invalid_dimensions",
            mime,
            width,
            height,
        )
    except _DECODE_ERRORS:
        return fail(
            "invalid_image",
            "이미지 구조가 손상되었거나 잘렸습니다.",
            "file_corrupted",
            mime,
            width,
            height,
        )

    if representative and ((width == 1 and height == 1) or not visible):
        return fail(
            "invalid_image",
            "자리표시자 또는 완전히 투명한 이미지입니다.",
            "placeholder_image",
            mime,
            width,
            height,
        )

    warnings: list[str] = []
    if representative:
        long_edge = max(width, height)
        short_edge = min(width, height)
        if long_edge < min_long_edge or short_edge < min_short_edge:
            warnings.append("low_resolution")
        if short_edge > 0 and long_edge / short_edge > max_aspect_ratio:
            warnings.append("extreme_aspect_ratio")
    return _check(
        ok=True,
        mime=mime,
        width=width,
        height=height,
        error_code=None,
        message="ok",
        result="low_resolution" if "low_resolution" in warnings else "valid_image",
        digest=digest,
        size_bytes=size_bytes,
        warnings=warnings,
    )
