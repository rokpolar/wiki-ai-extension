"""Build Studio client: titles, previews, the HTTP session, partial failures and render jobs."""

import asyncio
import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from types import SimpleNamespace

import pytest
import requests
from PIL import Image

from app.mcp_server.main import mcp
from app.mcp_server.tools import studio
from tests.support.mcp_tools import tool_definition

JOB = "a" * 24
SHAPES = [{"kind": "box", "name": "body", "center": [0, 0, 0], "size": [100, 40, 200]}]
SERVICE = {"X-Studio-Service-Token": "svc", "X-Studio-On-Behalf-Of": "member"}
READY = {
    "job_id": JOB,
    "status": "ready",
    "preview": "UklGRg==",
    "inspection_sheet": "UklGRhAA",
    "metrics": {"dimensions_mm": [100.0, 40.0, 200.0]},
    "validation": {"verdict": "pass", "eligible": True, "issues": []},
}
PAGE = {"exists": True, "source": "mediawiki", "wikiTitle": "RTX 5090"}
REAL_SEND = requests.adapters.HTTPAdapter.send  # conftest blocks it for every test


def call(name, **kwargs):
    return asyncio.run(tool_definition(mcp, name).fn(**kwargs))


@pytest.fixture
def session(monkeypatch):
    """An approved member; the read and the write session are the same account."""
    account = studio.context.WikiSession(
        username="member", wiki_cookies={"s": "1"}, groups=["user"]
    )
    monkeypatch.setattr(studio.context, "_session", lambda: account)
    monkeypatch.setattr(studio.context, "_write_session", lambda: account)
    monkeypatch.delenv("STUDIO_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    return account


@pytest.fixture
def api(monkeypatch):
    """Answer Studio requests from ``api.replies`` (path to reply or list of replies)."""
    fake = SimpleNamespace(replies={}, sent=[])

    def request(path, method="GET", **kwargs):
        fake.sent.append((method, path, kwargs))
        reply = fake.replies[path]
        return dict(reply.pop(0) if isinstance(reply, list) else reply)

    monkeypatch.setattr(studio, "request", request)
    fake.paths = lambda: [path for _, path, _ in fake.sent]
    return fake


# Titles.


@pytest.mark.parametrize(
    "title",
    [
        "대문",
        " 대문_",
        "Main Page",
        "main_page",
        "RTX 5090/후기/홍길동",
        "RTX 5090/ 후기 /홍길동",
        "RTX_5090/후기",
        "후기/RTX 5090",
        "사용자:홍길동",
        "사용자_토론:홍길동",
        "File:X.png",
        " special : Foo",
        ":RTX 5090",
        "_:RTX 5090",
        "",
        " _ ",
        None,
        *(f"RTX{char}5090" for char in "#[]{}<>|\x00\n\x7f\x85"),
    ],
)
def test_titles_that_are_not_products_never_reach_studio_or_the_wiki(
    monkeypatch, session, api, title
):
    monkeypatch.setattr(studio, "WikiApi", lambda **kw: pytest.fail("must not edit the wiki"))
    invalid = {"error": "invalid_page_title"}
    assert studio._render(session, title, "gpu", SHAPES, True) == invalid
    assert studio._register(session, title, "gpu", None, None, JOB, True) == invalid
    assert studio._ensure_wiki_page(session, title) == invalid
    assert studio._model_info(title) == invalid
    assert studio._upload_session(session, title, "gpu") == invalid
    assert api.sent == []


@pytest.mark.parametrize(
    "title",
    [
        "RTX 5090",
        "Ncase: M2 Round",
        "Lian Li A4-H2O: Special Edition",
        "대문 케이스",
        "사용후기 케이스",
        "Fan 120/140",
        "Noctua NH-L9a (AM5) & Co.",
    ],
)
def test_ordinary_titles_stay_valid(title):
    assert not studio._invalid_title(title)


def test_a_title_that_resolves_to_a_review_or_the_main_page_is_refused(session, api):
    for canonical in ("대문", "RTX 5090/후기/홍길동"):
        api.replies = {"/wiki/verify": {**PAGE, "exists": False, "wikiTitle": canonical}}
        assert studio._register(session, "RTX 5090", "gpu", None, None, JOB, True) == {
            "error": "invalid_page_title"
        }
    assert api.paths() == ["/wiki/verify"] * 2


# Publishing order and partial failures.


def generate(**kwargs):
    blocks = call(
        "generate_3d_model", page_title="RTX 5090", category="gpu", shapes=SHAPES, **kwargs
    )
    return json.loads(blocks[0].text), blocks[1:]


def test_a_missing_page_is_created_only_after_studio_asks_for_it(monkeypatch, session, api):
    register = f"/render/{JOB}/register"
    api.replies = {
        "/wiki/verify": [{**PAGE, "exists": False}, {**PAGE, "exists": False}, PAGE],
        "/render": READY,
        register: [
            {"error": "x", "status": 422, "detail": {"code": "wiki_page_required"}},
            {"id": "sub", "status": "approved"},
        ],
    }

    def create(account, title):
        assert title == "RTX 5090"
        api.sent.append(("", "create", {}))

    monkeypatch.setattr(studio, "_ensure_wiki_page", create)
    payload, _ = generate(publish=True)
    assert payload["submission"] == {"id": "sub", "status": "approved"}
    assert api.paths() == [
        "/wiki/verify",
        "/render",
        "/wiki/verify",  # rendering took a while, so the page is checked again
        register,
        "create",
        "/wiki/verify",
        register,
    ]
    timeouts = [kw.get("timeout") for _, path, kw in api.sent if path == register]
    assert timeouts == [studio._REGISTER_TIMEOUT] * 2 and studio._REGISTER_TIMEOUT[1] == 120


@pytest.mark.parametrize(
    "failure",
    [
        {"error": "studio_request_failed", "status": 409, "detail": "conflict"},
        {"error": "studio_outcome_unknown"},
    ],
)
def test_a_failed_registration_keeps_the_render(session, api, failure):
    api.replies = {"/wiki/verify": PAGE, "/render": READY, f"/render/{JOB}/register": failure}
    payload, images = generate(publish=True)
    assert payload["submission_error"] == failure and "submission" not in payload
    assert payload["job_id"] == JOB and payload["status"] == "ready" and "error" not in payload
    assert payload["validation"] == READY["validation"] and payload["metrics"] == READY["metrics"]
    assert [image.data for image in images] == ["UklGRhAA"]


def test_a_page_problem_after_rendering_keeps_the_render(session, api):
    api.replies = {"/wiki/verify": [PAGE, {"error": "studio_unavailable"}], "/render": READY}
    payload, images = generate(publish=True)
    assert payload["submission_error"] == {"error": "wiki_unavailable"}
    assert payload["job_id"] == JOB and images
    assert f"/render/{JOB}/register" not in api.paths()


def test_a_queued_render_is_neither_registered_nor_repeated(session, api):
    api.replies = {"/wiki/verify": PAGE, "/render": {"job_id": JOB, "status": "queued"}}
    payload, images = generate(publish=True)
    assert payload["status"] == "queued" and payload["job_id"] == JOB and payload["message"]
    assert "submission" not in payload and "submission_error" not in payload and not images
    assert api.paths() == ["/wiki/verify", "/render"]


def test_a_refused_render_is_not_reported_as_queued(session, api):
    full = {
        "error": "studio_request_failed",
        "status": 429,
        "detail": {"code": "render_queue_full"},
        "retry_after_seconds": 30,
    }
    api.replies = {"/wiki/verify": PAGE, "/render": full}
    payload, images = generate(publish=True)
    assert payload == full and not images and api.paths() == ["/wiki/verify", "/render"]


def test_a_publish_that_went_to_review_is_not_reported_as_published(session, api):
    register = f"/render/{JOB}/register"
    api.replies = {"/wiki/verify": PAGE, register: {"id": "sub", "status": "pending"}}
    args = {"page_title": "RTX 5090", "category": "gpu", "job_id": JOB}
    result = call("register_3d_model", publish=True, **args)
    assert result["status"] == "pending" and result["published"] is False and result["message"]
    # Asking for a review is not a refusal to publish.
    assert call("register_3d_model", **args) == {"id": "sub", "status": "pending"}
    api.replies[register] = {"id": "sub", "status": "approved"}
    assert call("register_3d_model", publish=True, **args) == {"id": "sub", "status": "approved"}


# Preview images.


def encoded(image, fmt, **options):
    output = BytesIO()
    image.save(output, fmt, **options)
    return output.getvalue()


def noise(width, height, mode="RGB"):
    return Image.effect_noise((width, height), 120).convert(mode)


def preview_sent(monkeypatch, session, api, content, mime):
    """Register an uploaded GLB with this preview; return the image Studio receives."""
    glb = b"glTF" + (2).to_bytes(4, "little") + (20).to_bytes(4, "little") + bytes(8)
    monkeypatch.setattr(studio, "fetch", lambda url, **kw: SimpleNamespace(status=200, content=glb))
    image = {"mime": mime, "base64": base64.b64encode(content).decode()}
    monkeypatch.setattr(studio, "download_chatgpt_image", lambda info: image)
    api.replies = {"/submissions": {"id": "sub", "status": "pending"}}
    file = studio.context.ChatGPTFile(download_url="https://files.test/x", file_id="f")
    result = studio._register(session, "RTX 5090", "gpu", file, file, None, False)
    if result.get("error"):
        assert api.sent == []
        return result
    uri = api.sent[-1][2]["data"]["previewThumbnail"]
    # The rules of ModelSubmission.previewThumbnail in Studio.
    kind, data = re.fullmatch(r"data:image/(webp|jpeg);base64,([A-Za-z0-9+/]+=*)", uri).groups()
    raw = base64.b64decode(data, validate=True)
    if kind == "webp":
        assert len(uri) <= 350_100 and len(raw) <= 262_144
        assert raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    else:
        assert len(uri) <= 36_000
    return raw


def test_png_preview_becomes_webp_and_keeps_transparency(monkeypatch, session, api):
    source = Image.new("RGBA", (400, 300), (200, 30, 30, 255))
    source.paste((0, 0, 0, 0), (0, 0, 200, 300))
    raw = preview_sent(monkeypatch, session, api, encoded(source, "PNG"), "image/png")
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "WEBP" and image.size == (400, 300)
        assert image.getpixel((50, 150))[3] == 0 and image.getpixel((350, 150))[3] == 255


@pytest.mark.parametrize("mode,color,expected", [("I;16", 40000, 156), ("L", 90, 90)])
def test_grey_png_preview_keeps_its_brightness(monkeypatch, session, api, mode, color, expected):
    content = encoded(Image.new(mode, (64, 64), color), "PNG")
    raw = preview_sent(monkeypatch, session, api, content, "image/png")
    with Image.open(BytesIO(raw)) as image:
        assert abs(image.convert("L").getpixel((32, 32)) - expected) <= 3


def test_large_jpeg_preview_is_turned_upright_and_shrunk(monkeypatch, session, api):
    source = noise(3000, 2000)
    source.paste((255, 0, 0), (0, 0, 3000, 1000))  # stored on top, shown on the right
    exif = Image.Exif()
    exif[0x0112] = 6
    content = encoded(source, "JPEG", quality=95, exif=exif)
    assert len(content) > 262_144
    raw = preview_sent(monkeypatch, session, api, content, "image/jpeg")
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "WEBP" and not image.getexif()
        width, height = image.size
        assert max(width, height) <= 1280 and abs(width / height - 2 / 3) < 0.01
        red = image.convert("RGB").getpixel((width * 3 // 4, height // 2))
        assert red[0] > 200 and red[1] < 60 and red[2] < 60


def test_a_jpeg_just_over_the_uri_limit_is_converted_and_a_small_one_is_kept(
    monkeypatch, session, api
):
    small = encoded(Image.new("RGB", (320, 240), "navy"), "JPEG")
    assert preview_sent(monkeypatch, session, api, small, "image/jpeg") == small
    medium = encoded(noise(320, 240), "JPEG", quality=80)
    assert 36_000 < len(medium) * 4 / 3 + 23 < 262_144
    assert preview_sent(monkeypatch, session, api, medium, "image/jpeg")[8:12] == b"WEBP"


def test_valid_webp_preview_is_kept_and_an_oversized_one_is_shrunk(monkeypatch, session, api):
    small = encoded(Image.new("RGB", (320, 240), "navy"), "WEBP")
    assert preview_sent(monkeypatch, session, api, small, "image/webp") == small
    large = encoded(noise(1600, 1600), "WEBP", quality=95)
    assert len(large) > 262_144
    assert preview_sent(monkeypatch, session, api, large, "image/webp") != large


def test_undecodable_or_huge_previews_are_refused(monkeypatch, session, api):
    refused = {"error": "attachment_invalid_or_unavailable"}
    broken = encoded(noise(64, 64), "PNG")[:200]
    assert preview_sent(monkeypatch, session, api, broken, "image/png") == refused
    monkeypatch.setattr(studio, "MAX_PIXELS", 99)
    huge = encoded(Image.new("RGB", (10, 10)), "PNG")
    assert preview_sent(monkeypatch, session, api, huge, "image/png") == refused


# The HTTP session, against a real local server.


@pytest.fixture
def server(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.path, dict(self.headers), self.client_address[1]))
            if self.path.endswith("/drop"):
                self.close_connection = True
                return
            status, headers, body = {
                "/redirect": (302, {"Location": "/elsewhere"}, b""),
                "/busy": (429, {"Retry-After": "30"}, b'{"detail": {"code": "full"}}'),
                "/gateway": (504, {}, b"<html>"),
            }.get(self.path, (200, {"Set-Cookie": "sid=alice; Path=/"}, b'{"ok": true}'))
            self.send_response(status)
            for name, value in {**headers, "Content-Length": str(len(body))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

        def log_message(self, *args):
            pass

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", REAL_SEND)
    monkeypatch.setattr(studio, "_local", threading.local())
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setenv("STUDIO_API_URL", f"http://127.0.0.1:{httpd.server_port}")
    yield seen
    studio._http_session().close()
    httpd.shutdown()
    httpd.server_close()


def test_one_connection_serves_users_without_mixing_their_identity(monkeypatch, tmp_path, server):
    netrc = tmp_path / "netrc"
    netrc.write_text("machine 127.0.0.1 login leaked password leaked\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    for name in ("alice", "bob"):
        assert studio.request("/x", headers={"X-Studio-On-Behalf-Of": name}) == {"ok": True}
    assert studio.request("/x") == {"ok": True}
    headers = [request[2] for request in server]
    assert [h.get("X-Studio-On-Behalf-Of") for h in headers] == ["alice", "bob", None]
    assert not any("Cookie" in h or "Authorization" in h for h in headers)
    assert len({port for *_, port in server}) == 1  # the connection was reused
    assert not studio._http_session().cookies


def test_each_thread_has_its_own_strict_session(monkeypatch):
    monkeypatch.setattr(studio, "_local", threading.local())
    found = []
    thread = threading.Thread(target=lambda: found.append(studio._http_session()))
    thread.start()
    thread.join()
    mine = studio._http_session()
    assert mine is studio._http_session() and mine is not found[0]
    assert mine.verify is True and mine.trust_env is False
    assert mine.get_adapter("https://x").max_retries.total == 0


def test_redirects_are_not_followed(server):
    assert studio.request("/redirect") == {"error": "studio_invalid_response", "status": 302}
    assert [path for _, path, *_ in server] == ["/redirect"]


def test_an_ambiguous_post_is_reported_and_never_repeated(monkeypatch, server):
    assert studio.request("/drop", "POST", json={})["error"] == "studio_outcome_unknown"
    assert len(server) == 1
    gateway = studio.request("/gateway", "POST", json={})
    assert gateway["error"] == "studio_outcome_unknown" and gateway["status"] == 504
    assert len(server) == 2
    # Reads change nothing, so they are simply unavailable.
    assert studio.request("/drop") == {"error": "studio_unavailable"}
    assert studio.request("/gateway") == {"error": "studio_invalid_response", "status": 504}


def test_a_post_that_never_left_is_unavailable(monkeypatch, server):
    monkeypatch.setenv("STUDIO_API_URL", "http://127.0.0.1:1")
    assert studio.request("/x", "POST", json={}) == {"error": "studio_unavailable"}
    assert server == []


def test_retry_after_is_passed_on(server):
    assert studio.request("/busy", "POST", json={}) == {
        "error": "studio_request_failed",
        "status": 429,
        "detail": {"code": "full"},
        "retry_after_seconds": 30,
    }


# Public addresses.


@pytest.mark.parametrize(
    "internal",
    [
        "http://studio:8000/api/studio",
        "https://studio/api/studio",
        "http://127.0.0.1:8000/api/studio",
        "https://10.0.0.5/api/studio",
        "https://[::1]:8000/api/studio",
        "https://studio.internal/api/studio",
        "http://studio.example.org/api/studio",
        "https://user:secret@studio.example.org/api/studio",
        "https://[broken/api/studio",
    ],
)
def test_internal_addresses_are_never_shown(monkeypatch, internal):
    monkeypatch.setenv("STUDIO_API_URL", internal)
    monkeypatch.delenv("STUDIO_PUBLIC_API_URL", raising=False)
    official = "https://sffwiki.org/build-studio/api/studio/validate"
    assert studio._public_url("/api/studio/validate") == official
    monkeypatch.setenv("STUDIO_PUBLIC_API_URL", "")
    assert studio._public_url("/api/studio/validate") == official
    monkeypatch.setenv("STUDIO_PUBLIC_API_URL", "https://wiki.test/3d/api/studio/")
    assert studio._public_url("/api/studio/validate") == "https://wiki.test/3d/api/studio/validate"


def test_a_public_api_address_is_used_as_it_is(monkeypatch):
    monkeypatch.delenv("STUDIO_PUBLIC_API_URL", raising=False)
    monkeypatch.setenv("STUDIO_API_URL", "https://studio.example.org/api/studio")
    assert studio._public_url("/api/studio/x") == "https://studio.example.org/api/studio/x"
    monkeypatch.setenv("STUDIO_API_URL", "")
    assert studio._api_url() == "https://sffwiki.org/build-studio/api/studio"
