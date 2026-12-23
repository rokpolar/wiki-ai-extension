"""find_page_images (parallel, time-capped, deduplicated, source-ranked) and
upload_wiki_image (upload only, URL or attachment, provenance recorded, bytes checked).
"""

import hashlib
import re
import threading
import time
from io import BytesIO

import pytest
from PIL import Image

from app.images import flow as photo_flow
from app.integrations import http
from app.integrations.http import FetchResult
from app.integrations.mediawiki import uploads
from app.integrations.mediawiki.revisions import PageSnapshot
from app.wiki import media
from tests.image_samples import jpeg, png
from tests.support.v2_wiki import SESSION

OFFICIAL = "https://www.fractal-design.com/products/terra"
REVIEW = "https://www.techpowerup.com/review/fractal-terra"
COMMONS = "https://commons.wikimedia.org/wiki/File:Terra.jpg"
PAGES = {
    OFFICIAL: """<html><head>
        <meta property="og:image" content="https://www.fractal-design.com/img/terra.jpg">
        </head><body>
        <img src="https://www.fractal-design.com/img/terra-300x200.jpg" alt="Terra">
        <img src="https://www.fractal-design.com/img/terra.jpg?w=300&q=80" alt="Terra">
        <img src="/img/logo.png" class="logo">
        </body></html>""",
    REVIEW: '<img src="https://www.techpowerup.com/img/terra-front.jpg" alt="Terra front">',
    COMMONS: '<img src="https://upload.wikimedia.org/wikipedia/commons/a/ab/Terra.jpg">',
}


@pytest.fixture
def pages(monkeypatch):
    calls = []
    release = threading.Event()

    def fetcher(url):
        calls.append(url)
        if "slow" in url:
            release.wait(5)
        if "blocked" in url:
            raise ConnectionError("remote_block")
        return {"url": url, "status": 200, "text": PAGES.get(url, "")}

    checked = []

    def image_check(url):
        checked.append(url)
        if "slowimg" in url:
            release.wait(5)
        if "logo" in url:
            return None, {"status": "failed", "error_code": "invalid_image"}
        return b"x", {"status": "validated", "mime": "image/jpeg", "width": 1600, "height": 1200}

    monkeypatch.setattr(media, "default_html_fetcher", fetcher)
    monkeypatch.setattr(media, "fetch_external_image", image_check)
    yield type("Pages", (), {"calls": calls, "checked": checked, "release": release})
    release.set()


def test_candidates_are_deduplicated_and_ranked_by_source(pages):
    result = media.find_page_images(
        [REVIEW, OFFICIAL, COMMONS], product_name="Fractal Design Terra"
    )
    assert not result["partial"] and result["failures"] == []
    urls = [c["image_url"] for c in result["candidates"]]
    # Three resized copies of terra.jpg collapse to one candidate.
    assert sum("fractal-design.com/img/terra" in u for u in urls) == 1
    assert "https://www.fractal-design.com/img/logo.png" not in urls
    kinds = [c["source_type"] for c in result["candidates"]]
    assert kinds == ["official_or_commons", "official_or_commons", "review_or_third_party"]
    review = result["candidates"][-1]
    assert review["source_page_url"] == REVIEW and "제3자" in review["note"]
    assert set(review) >= {
        "image_url",
        "source_page_url",
        "width",
        "height",
        "mime",
        "alt",
        "source_type",
        "score",
    }
    assert review["width"] == 1600 and review["mime"] == "image/jpeg"
    assert all("note" not in c for c in result["candidates"][:2])


def test_source_type_classification():
    assert media.source_type("https://upload.wikimedia.org/a.jpg", REVIEW) == "official_or_commons"
    assert media.source_type("https://cdn.x/a.jpg", "https://press.asus.com/x") == (
        "official_or_commons"
    )
    assert media.source_type("https://cdn.x/a.jpg", "https://www.seasonic.com/p") == (
        "official_or_commons"
    )
    assert media.source_type(
        "https://a/b.jpg", "https://www.silverstonetek.com/p", "SilverStone SG13"
    ) == ("official_or_commons")
    assert media.source_type("https://a/b.jpg", "https://www.danawa.com/p", "SilverStone SG13") == (
        "review_or_third_party"
    )


def test_slow_pages_return_partial_results_within_the_time_limit(pages, monkeypatch):
    monkeypatch.setattr(media, "TOTAL_TIMEOUT_SEC", 1.0)
    monkeypatch.setattr(media, "PAGE_PHASE_SEC", 0.4)
    started = time.monotonic()
    result = media.find_page_images(
        ["https://slow.example/p", OFFICIAL, "https://blocked.example/p"], product_name="Terra"
    )
    assert time.monotonic() - started < 1.5
    assert result["partial"]
    assert {"url": "https://slow.example/p", "reason": "timeout"} in result["failures"]
    assert {"url": "https://blocked.example/p", "reason": "remote_block"} in result["failures"]
    assert result["candidates"][0]["source_page_url"] == OFFICIAL


def test_pages_are_read_in_parallel(pages, monkeypatch):
    monkeypatch.setattr(media, "TOTAL_TIMEOUT_SEC", 1.0)
    monkeypatch.setattr(media, "PAGE_PHASE_SEC", 0.5)
    started = time.monotonic()
    media.find_page_images([f"https://slow{n}.example/p" for n in range(5)])
    # Five 5-second reads finish (as timeouts) in one page phase, not one after another.
    assert time.monotonic() - started < 1.5
    assert len(pages.calls) == 5


def test_slow_image_checks_leave_out_only_that_image(pages, monkeypatch):
    monkeypatch.setattr(media, "TOTAL_TIMEOUT_SEC", 1.0)
    PAGES["https://shop.example/p"] = (
        '<img src="https://shop.example/slowimg.jpg"><img src="https://shop.example/ok.jpg">'
    )
    try:
        result = media.find_page_images(["https://shop.example/p"])
    finally:
        PAGES.pop("https://shop.example/p")
    assert result["partial"]
    assert [c["image_url"] for c in result["candidates"]] == ["https://shop.example/ok.jpg"]


def test_url_limit_and_empty_result(pages):
    urls = [f"https://site{n}.example/p" for n in range(7)]
    result = media.find_page_images(urls)
    assert len(pages.calls) == 5
    assert [f["reason"] for f in result["failures"]] == ["url_limit", "url_limit"]
    assert result["partial"] and result["candidates"] == []
    assert "next_action" in result


# Upload.


def rotated_jpeg(width, height, orientation):
    exif = Image.Exif()
    exif[0x0112] = orientation
    out = BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(out, format="JPEG", exif=exif)
    return out.getvalue()


class FakeSite:
    logged_in = True
    rights = ("read", "edit", "upload")
    auto_rotate = False

    def __init__(self):
        self.opened = 0
        self.rechecks = 0
        self.files: dict[str, dict] = {}
        self.attempts: list[str] = []
        self.warnings: list[dict] = []

    def upload(self, fileobj, filename, comment, ignore, description=None):
        content = fileobj.read()
        self.attempts.append(filename)
        if self.warnings:
            return {"upload": {"result": "Warning", "warnings": self.warnings.pop(0)}}
        self.files[filename] = {"content": content, "description": description}
        return {"upload": {"result": "Success", "filename": filename}}

    def get(self, action, **params):
        assert (action, params["meta"]) == ("query", "userinfo")
        self.rechecks += 1
        return {"query": {"userinfo": {"rights": list(self.rights)}}}

    def file_page(self, title, **_kwargs):
        name = title.split(":", 1)[1]
        record = self.files.get(name)
        text = record["description"] if record else ""
        return PageSnapshot(title, bool(record), 5 if record else None, None, text or "", "u")

    def verify(self, name):
        record = self.files.get(name)
        if not record:
            return {"status": "failed", "error_code": "verification_failed", "filename": name}
        image = Image.open(BytesIO(record["content"]))
        mime = {"JPEG": "image/jpeg", "PNG": "image/png"}[image.format]
        width, height = image.size
        if self.auto_rotate and image.getexif().get(0x0112) in {5, 6, 7, 8}:
            width, height = height, width
        return {
            "status": "verified",
            "filename": name,
            "mime": mime,
            "width": width,
            "height": height,
            "url": f"https://wiki.test/images/{name}",
        }


@pytest.fixture
def site(monkeypatch):
    fake = FakeSite()

    def open_site(cookies):
        assert cookies == SESSION.wiki_cookies
        fake.opened += 1
        return fake

    monkeypatch.setattr(uploads, "user_site", open_site)
    monkeypatch.setattr(uploads, "get_page_snapshot", fake.file_page)
    monkeypatch.setattr(photo_flow, "verify_wiki_file", fake.verify)
    fake.batches = []

    def verify_files(names):
        fake.batches.append(list(names))
        return {name: fake.verify(name) for name in names}

    monkeypatch.setattr(photo_flow, "verify_wiki_files", verify_files)
    return fake


def serve(monkeypatch, module, content, mime="image/jpeg"):
    monkeypatch.setattr(
        module,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": mime}, content),
    )


IMAGE_URL = "https://www.fractal-design.com/img/terra.jpg"


def upload(**kwargs):
    kwargs.setdefault("page_title", "Fractal Design Terra")
    return media.upload_wiki_image(session=SESSION, **kwargs)


def test_url_upload_records_source_and_hash_on_the_file_page(site, monkeypatch):
    from app.images import candidates

    content = jpeg(1200, 900)
    serve(monkeypatch, candidates, content)
    result = upload(image_url=IMAGE_URL, source_page_url=OFFICIAL)
    assert result["status"] == "verified" and result["provenance_status"] == "written"
    name = result["filename"]
    digest = hashlib.sha256(content).hexdigest()
    assert re.fullmatch(rf"Fractal_Design_Terra_terra_{digest[:12]}\.jpg", name)
    assert (result["width"], result["height"], result["mime"]) == (1200, 900, "image/jpeg")
    description = site.files[name]["description"]
    assert f"* 원본 출처: {OFFICIAL}" in description
    assert f"* 원본 이미지: {IMAGE_URL}" in description
    assert f"* SHA256: {digest}" in description
    assert "save_wiki_page" in result["next_action"]


def test_name_collision_retries_under_a_new_name_without_overwriting(site, monkeypatch):
    from app.images import candidates

    serve(monkeypatch, candidates, jpeg(1200, 900))
    site.warnings = [{"exists": "Fractal_Design_Terra_terra.jpg"}]
    result = upload(image_url=IMAGE_URL)
    assert result["status"] == "verified"
    first, second = site.attempts
    assert first != second and result["filename"] == second
    assert second.startswith(first.rsplit(".", 1)[0] + "_")


def test_identical_file_elsewhere_is_reused(site, monkeypatch):
    from app.images import candidates

    content = jpeg(1200, 900)
    serve(monkeypatch, candidates, content)
    site.files["Existing.jpg"] = {"content": content, "description": "기존"}
    site.warnings = [{"duplicate": ["Existing.jpg"]}]

    def append(title, text, **_kwargs):
        site.files[title.split(":", 1)[1]]["description"] = text
        return site.file_page(title)

    monkeypatch.setattr(uploads, "update_page", append)
    result = upload(image_url=IMAGE_URL)
    assert result["filename"] == "Existing.jpg" and result["upload_status"] == "reused"
    assert result["status"] == "verified" and result["provenance_status"] == "written"
    description = site.files["Existing.jpg"]["description"]
    assert description.startswith("기존\n\n== 파일 정보 ==") and IMAGE_URL in description


def test_attached_photo_is_downloaded_and_uploaded_as_the_users(site, monkeypatch):
    from app.images import files

    serve(monkeypatch, files, png(800, 600), mime="image/png")
    photo = {
        "download_url": "https://files.oaiusercontent.com/f",
        "file_id": "f1",
        "file_name": "my case.png",
    }
    result = upload(photo=photo, description="직접 찍은 사진")
    assert result["status"] == "verified" and result["mime"] == "image/png"
    description = site.files[result["filename"]]["description"]
    assert "* 원본 출처: ChatGPT 사용자 첨부" in description
    assert "* 저작자/권리자: Alice" in description
    assert "* 이용 근거: 직접 찍은 사진" in description


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"image_url": IMAGE_URL, "photo": {"download_url": "https://x/y", "file_id": "1"}}],
)
def test_exactly_one_image_source(site, kwargs):
    result = upload(**kwargs)
    assert result["error_code"] == "invalid_request" and not site.attempts


@pytest.mark.parametrize(
    "url", ["https://files.oaiusercontent.com/file-abc?sig=x", "https://files.openai.com/x.png"]
)
def test_chatgpt_file_urls_point_to_the_photo_parameter(site, url):
    result = upload(image_url=url)
    assert result["error_code"] == "use_photo_parameter" and "photo" in result["message"]
    assert not site.attempts


def test_private_addresses_are_blocked(site, monkeypatch):
    monkeypatch.setattr(http, "resolve_host", lambda host: ["127.0.0.1"])
    result = upload(image_url="https://internal.example/terra.jpg")
    assert result["status"] == "failed" and result["error_code"] == "source_blocked"
    assert not site.attempts


@pytest.mark.parametrize(
    "content,code",
    [(b"<html>not an image</html>", "invalid_image"), (png(1, 1), "invalid_image")],
)
def test_corrupt_or_placeholder_bytes_are_refused(site, monkeypatch, content, code):
    from app.images import candidates

    serve(monkeypatch, candidates, content, mime="image/png")
    result = upload(image_url="https://cdn.example/terra.png")
    assert result["status"] == "failed" and result["error_code"] == code
    assert not site.attempts


def test_small_but_real_images_upload(site, monkeypatch):
    """Low resolution is a quality note, not a refusal, for an image the model chose."""
    from app.images import candidates

    serve(monkeypatch, candidates, jpeg(320, 240))
    result = upload(image_url="https://cdn.example/terra-small.jpg")
    assert result["status"] == "verified"


def test_url_upload_passes_referer_and_cleans_script_filename(site, monkeypatch):
    from app.images import candidates

    seen_headers = []
    content = png(900, 600)

    def fake_fetch(url, **kw):
        seen_headers.append((url, kw.get("headers")))
        return FetchResult(url, 200, {"content-type": "application/octet-stream"}, content)

    monkeypatch.setattr(candidates, "fetch", fake_fetch)
    dc_page = "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1816214&page=1"
    dc_img = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=abc"
    result = upload(page_title="Seagate ST5000LM000", image_url=dc_img, source_page_url=dc_page)
    assert result["status"] == "verified"
    assert seen_headers == [(dc_img, {"Referer": dc_page})]
    assert "viewimage" not in result["filename"].lower()
    assert result["filename"].startswith("Seagate_ST5000LM000_")


def test_extract_from_source_page_uploads_all_post_images_as_batch(site, monkeypatch):
    from app.images import candidates

    dc_page = "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1816214&page=1"
    img1 = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=1"
    img2 = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=2"
    img3 = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=3"
    monkeypatch.setattr(
        media,
        "fetch_post_images",
        lambda url, max_images=20: (
            [
                {"image_url": img1, "alt": "", "source_page_url": url},
                {"image_url": img2, "alt": "", "source_page_url": url},
                {"image_url": img3, "alt": "", "source_page_url": url},
            ],
            None,
        ),
    )

    payloads = {img1: jpeg(1000, 800), img2: png(900, 600), img3: b"not-an-image"}
    seen_referers = []

    def fake_fetch(url, **kw):
        seen_referers.append(kw.get("headers"))
        mime = "application/octet-stream" if url != img3 else "text/html"
        return FetchResult(url, 200, {"content-type": mime}, payloads[url])

    monkeypatch.setattr(candidates, "fetch", fake_fetch)
    result = upload(
        page_title="Seagate ST5000LM000",
        source_page_url=dc_page,
        extract_from_source_page=True,
    )
    assert result["status"] == "verified"
    assert result["uploaded_count"] == 2 and result["failed_count"] == 1
    assert result["filename"] == result["filenames"][0]
    assert result["gallery_filenames"] == result["filenames"][1:]
    assert all(hdr == {"Referer": dc_page} for hdr in seen_referers)
    assert "gallery_filenames" in result["next_action"]


def test_find_page_images_extracts_dcinside_post_images_with_referer(monkeypatch):
    dc_page = "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1816214&page=1"
    dc_img = "https://dcimg8.dcinside.co.kr/viewimage.php?id=sff&no=111"
    dc_html = f"""<html><body>
    <img src="https://nstatic.dcinside.com/banner.jpg">
    <div class="write_div">
      <img class="lazy" src="https://nstatic.dcinside.com/dc/m/img/gallview_loading_ori.gif"
           data-original="{dc_img}" alt="실물">
    </div>
    </body></html>"""
    seen = []

    monkeypatch.setattr(
        media, "default_html_fetcher", lambda url: {"url": url, "status": 200, "text": dc_html}
    )

    def fake_check(url, *, referer=""):
        seen.append((url, referer))
        return b"img", {"status": "validated", "mime": "image/png", "width": 1000, "height": 800}

    monkeypatch.setattr(media, "fetch_external_image", fake_check)
    result = media.find_page_images([dc_page], limit=10)
    assert seen == [(dc_img, dc_page)]
    assert [c["image_url"] for c in result["candidates"]] == [dc_img]


def test_find_page_images_reports_js_challenge_as_remote_block(monkeypatch):
    url = "https://vendor.example/product/123"
    challenge_html = (
        "<html><head><title>Just a moment...</title></head><body>cf-chl-opt</body></html>"
    )
    monkeypatch.setattr(
        media, "default_html_fetcher", lambda u: {"url": u, "status": 200, "text": challenge_html}
    )
    result = media.find_page_images([url])
    assert result["candidates"] == []
    assert result["failures"] == [{"url": url, "reason": "remote_block"}]


# Rotated photos and declared MIME aliases.


@pytest.mark.parametrize("orientation", [5, 6, 7, 8])
@pytest.mark.parametrize("auto_rotate", [True, False])
def test_sideways_jpeg_is_verified_with_and_without_wiki_auto_rotation(
    site, monkeypatch, orientation, auto_rotate
):
    from app.images import candidates

    content = rotated_jpeg(1200, 900, orientation)
    serve(monkeypatch, candidates, content)
    site.auto_rotate = auto_rotate
    result = upload(image_url=IMAGE_URL)
    assert result["status"] == "verified"
    assert (result["width"], result["height"]) == ((900, 1200) if auto_rotate else (1200, 900))
    # The original bytes are uploaded, so the recorded hash is the source file's hash.
    stored = site.files[result["filename"]]
    assert stored["content"] == content
    assert f"* SHA256: {hashlib.sha256(content).hexdigest()}" in stored["description"]


@pytest.mark.parametrize("orientation", [None, 1, 2, 3, 4])
def test_swapped_size_of_an_upright_jpeg_is_still_a_mismatch(site, monkeypatch, orientation):
    from app.images import candidates

    content = rotated_jpeg(1200, 900, orientation) if orientation else jpeg(1200, 900)
    serve(monkeypatch, candidates, content)
    verify = site.verify
    monkeypatch.setattr(
        photo_flow, "verify_wiki_file", lambda name: {**verify(name), "width": 900, "height": 1200}
    )
    result = upload(image_url=IMAGE_URL)
    assert result["status"] == "failed" and result["error_code"] == "verification_failed"


def test_a_sideways_jpeg_with_another_size_is_still_a_mismatch(site, monkeypatch):
    from app.images import candidates

    serve(monkeypatch, candidates, rotated_jpeg(1200, 900, 6))
    verify = site.verify
    monkeypatch.setattr(
        photo_flow, "verify_wiki_file", lambda name: {**verify(name), "width": 900, "height": 1199}
    )
    assert upload(image_url=IMAGE_URL)["error_code"] == "verification_failed"


# Batches.

BATCH = [f"https://cdn.example/{n}.jpg" for n in range(6)]


def test_batch_shares_one_login_rechecks_rights_and_verifies_once(site, monkeypatch):
    monkeypatch.setattr(media, "_fetch_image", _numbered_image)
    result = upload(image_urls=BATCH)
    assert result["uploaded_count"] == 6 and result["failed_count"] == 0
    assert (site.opened, site.rechecks) == (1, 5)
    # Uploads and results keep the input order, and one query verifies every file.
    assert [site.files[n]["content"] for n in site.attempts] == [
        _numbered_image(url)[0] for url in BATCH
    ]
    assert site.batches == [site.attempts]
    assert result["filenames"] == site.attempts


def _numbered_image(url, referer=""):
    number = int(url.rsplit("/", 1)[-1].split(".")[0])
    content = jpeg(800 + number, 600)
    return content, {"mime": "image/jpeg", "width": 800 + number, "height": 600}


def test_batch_downloads_at_most_three_at_once_and_keeps_order(site, monkeypatch):
    lock, active, peak = threading.Lock(), [0], [0]
    together = threading.Barrier(3, timeout=5)

    def load(url, referer=""):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        if url in BATCH[:3]:
            together.wait()  # proves the first three really run together
        time.sleep(0.01)
        with lock:
            active[0] -= 1
        return _numbered_image(url)

    monkeypatch.setattr(media, "_fetch_image", load)
    result = upload(image_urls=BATCH)
    assert peak[0] == 3
    assert [f["width"] for f in result["files"]] == [800, 801, 802, 803, 804, 805]


def test_a_failure_in_the_middle_of_a_batch_keeps_the_others(site, monkeypatch):
    real_upload = site.upload

    def load(url, referer=""):
        if url == BATCH[1]:
            raise RuntimeError("download crashed")
        if url == BATCH[2]:
            return None, {"error_code": "source_blocked", "message": "HTTP 403"}
        return _numbered_image(url)

    def flaky(fileobj, filename, **kwargs):
        if filename.startswith("Fractal_Design_Terra_3_"):
            raise ConnectionError("upload lost")
        return real_upload(fileobj, filename, **kwargs)

    monkeypatch.setattr(media, "_fetch_image", load)
    monkeypatch.setattr(site, "upload", flaky)
    result = upload(image_urls=BATCH)
    assert [f["status"] for f in result["files"]] == [
        "verified",
        "failed",
        "failed",
        "failed",
        "verified",
        "verified",
    ]
    assert [f.get("error_code") for f in result["files"][1:4]] == [
        "upload_error",
        "source_blocked",
        "upload_error",
    ]
    assert [f["image_url"] for f in result["files"][1:4]] == BATCH[1:4]
    assert result["uploaded_count"] == 3 and result["failed_count"] == 3
    # The failed upload's Site is not reused.
    assert site.opened == 2


def test_rights_lost_during_a_batch_stop_the_remaining_uploads(site, monkeypatch):
    monkeypatch.setattr(media, "_fetch_image", _numbered_image)
    real_upload = site.upload

    def then_blocked(*args, **kwargs):
        site.rights = ("read",)
        return real_upload(*args, **kwargs)

    def open_site(cookies):
        site.opened += 1
        uploads.assert_can_edit(site)
        return site

    monkeypatch.setattr(site, "upload", then_blocked)
    monkeypatch.setattr(uploads, "user_site", open_site)
    result = upload(image_urls=BATCH[:3])
    assert len(site.attempts) == 1
    assert [f.get("error_code") for f in result["files"]] == [
        None,
        "upload_denied",
        "upload_denied",
    ]


def test_one_unverified_file_does_not_fail_the_batch(site, monkeypatch):
    monkeypatch.setattr(media, "_fetch_image", _numbered_image)
    verify = site.verify
    monkeypatch.setattr(
        site,
        "verify",
        lambda name: {**verify(name), "width": 1} if name == site.attempts[1] else verify(name),
    )
    result = upload(image_urls=BATCH[:3])
    assert [f["status"] for f in result["files"]] == ["verified", "failed", "verified"]
    assert result["files"][1]["error_code"] == "verification_failed"
