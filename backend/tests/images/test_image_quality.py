"""Image decoding and representative-quality policy use actual file bytes."""

import hashlib
import io

import pytest
from PIL import Image

from app.wikitext.image_check import inspect_image
from tests.image_samples import gif, jpeg, png

MAX = 10 * 1024 * 1024


def encoded(mode="RGBA", size=(640, 480), color=(20, 40, 60, 255), format="PNG"):
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, format=format)
    return out.getvalue()


def inspect(content, **kwargs):
    return inspect_image(content, max_bytes=MAX, representative=True, **kwargs)


@pytest.mark.parametrize(
    "content,mime",
    [
        (png(640, 480), "image/png"),
        (jpeg(640, 480), "image/jpeg"),
        (gif(640, 480), "image/gif"),
        (encoded(format="WEBP"), "image/webp"),
    ],
)
def test_full_decode_and_hash(content, mime):
    check = inspect(content)
    assert check.ok
    assert check.result == "valid_image"
    assert check.mime == mime
    assert check.sha256 == hashlib.sha256(content).hexdigest()
    assert check.size_bytes == len(content)
    assert check.aspect_ratio == pytest.approx(640 / 480)


@pytest.mark.parametrize(
    "content",
    [
        b"GIF89a\x01\x00\x01\x00\x00\x00\x00;",
        b"\xff\xd8\xff\xc0\x00\x0b\x08\x00\x03\x00\x04\x01\x01\x11\x00\xff\xd9",
        png(640, 480)[:-12],
    ],
)
def test_structural_headers_are_not_decodable_files(content):
    check = inspect(content)
    assert not check.ok
    assert check.result == "file_corrupted"
    assert check.error_code == "invalid_image"


def test_bad_png_pixel_data_with_valid_header_and_end():
    content = png(640, 480)
    pos = content.index(b"IDAT") + 5
    corrupt = content[:pos] + bytes([content[pos] ^ 255]) + content[pos + 1 :]
    assert inspect(corrupt).result == "file_corrupted"


def test_tracking_pixel_is_blocked_only_by_representative_policy():
    content = gif(1, 1)
    assert inspect_image(content, max_bytes=MAX).ok
    check = inspect(content)
    assert not check.ok
    assert check.result == "placeholder_image"


def test_transparent_image_is_blocked_but_cutout_is_not():
    transparent = encoded(color=(0, 0, 0, 0))
    assert inspect(transparent).result == "placeholder_image"
    image = Image.new("RGBA", (640, 480), (0, 0, 0, 0))
    image.paste((60, 80, 100, 255), (100, 100, 540, 380))
    out = io.BytesIO()
    image.save(out, format="PNG")
    assert inspect(out.getvalue()).result == "valid_image"


@pytest.mark.parametrize(
    "size,result",
    [
        ((82, 22), "low_resolution"),
        ((599, 300), "low_resolution"),
        ((600, 299), "low_resolution"),
        ((600, 300), "valid_image"),
        ((300, 600), "valid_image"),
    ],
)
def test_low_resolution_is_a_real_image_with_a_warning(size, result):
    check = inspect(png(*size))
    assert check.ok
    assert check.result == result
    assert ("low_resolution" in check.warnings) == (result == "low_resolution")


def test_aspect_ratio_requires_review():
    check = inspect(png(1800, 300))
    assert check.ok
    assert "extreme_aspect_ratio" in check.warnings


def test_configurable_minimum_and_limits():
    assert inspect(png(300, 200), min_long_edge=300, min_short_edge=200).result == "valid_image"
    assert not inspect_image(png(), max_bytes=1).ok
    check = inspect_image(png(30, 20), max_bytes=MAX, max_pixels=100)
    assert not check.ok
    assert check.error_code == "file_too_large"


def test_mime_extension_and_non_image():
    assert inspect(png(640, 480), filename="photo.jpg").result == "invalid_format"
    assert inspect(b"<html>captcha</html>").result == "invalid_format"
    assert inspect(b"").result == "invalid_format"


def test_animation_frame_budget_fails_closed():
    frames = [Image.new("RGB", (4, 4), (i, 255 - i, 0)) for i in range(101)]
    out = io.BytesIO()
    frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:], duration=20)
    check = inspect_image(out.getvalue(), max_bytes=MAX)
    assert not check.ok
    assert check.error_code == "file_too_large"
