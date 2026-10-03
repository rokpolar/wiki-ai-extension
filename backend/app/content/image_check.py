"""이미지 바이트의 형식, 크기, 손상 여부를 확인한다.

Pillow 없이 형식별 헤더와 종료 구조만 읽는다. 완전한 디코딩이 아니므로 결과는
"구조가 정상"이라는 뜻이고, 화면에 제대로 그려지는지는 위키 imageinfo로 다시 확인한다.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from app.content.images import detect_image_mime

MAX_PIXELS = 50_000_000
_EXTENSIONS = {
    "image/png": {"png"},
    "image/jpeg": {"jpg", "jpeg", "jpe"},
    "image/gif": {"gif"},
    "image/webp": {"webp"},
}


@dataclass(frozen=True)
class ImageCheck:
    ok: bool
    mime: str | None
    width: int | None
    height: int | None
    error_code: str | None
    message: str

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "mime": self.mime,
            "width": self.width,
            "height": self.height,
            "error_code": self.error_code,
            "message": self.message,
        }


def _fail(code: str, message: str, mime: str | None = None) -> ImageCheck:
    return ImageCheck(False, mime, None, None, code, message)


def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    if not data.rstrip(b"\x00").endswith(b"IEND\xaeB`\x82"):
        return None
    return struct.unpack(">II", data[16:24])


def _gif_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 10 or not data.rstrip(b"\x00").endswith(b"\x3b"):
        return None
    return struct.unpack("<HH", data[6:10])


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    if not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
        return None
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = struct.unpack(">H", data[index + 2 : index + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[index + 5 : index + 9])
            return width, height
        index += 2 + length
    return None


def _webp_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 30:
        return None
    declared = struct.unpack("<I", data[4:8])[0] + 8
    if declared > len(data):
        return None
    chunk = data[12:16]
    if chunk == b"VP8X":
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return width, height
    if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L" and data[20] == 0x2F:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


_SIZERS = {
    "image/png": _png_size,
    "image/gif": _gif_size,
    "image/jpeg": _jpeg_size,
    "image/webp": _webp_size,
}


def inspect_image(
    content: bytes,
    *,
    filename: str | None = None,
    max_bytes: int,
    max_pixels: int = MAX_PIXELS,
) -> ImageCheck:
    """바이트가 실제 PNG·JPEG·GIF·WEBP이고 구조가 끝까지 온전한지 확인한다."""
    if len(content) > max_bytes:
        return _fail("file_too_large", f"이미지가 {max_bytes:,} bytes를 넘습니다.")
    mime = detect_image_mime(content)
    if mime is None:
        return _fail("invalid_image", "PNG, JPEG, GIF, WEBP 이미지가 아닙니다.")
    if filename and "." in filename:
        extension = filename.rsplit(".", 1)[-1].casefold()
        known = {ext for values in _EXTENSIONS.values() for ext in values}
        if extension in known and extension not in _EXTENSIONS[mime]:
            return _fail(
                "invalid_image", f"확장자 .{extension}와 실제 형식 {mime}이 다릅니다.", mime
            )
    size = _SIZERS[mime](content)
    if not size or size[0] <= 0 or size[1] <= 0:
        return _fail("invalid_image", "이미지 구조가 손상되었거나 잘렸습니다.", mime)
    width, height = size
    if width * height > max_pixels:
        return _fail("file_too_large", f"이미지가 {max_pixels:,} 픽셀을 넘습니다.", mime)
    return ImageCheck(True, mime, width, height, None, "ok")
