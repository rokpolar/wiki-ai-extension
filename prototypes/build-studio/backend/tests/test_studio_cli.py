"""The one-file CLI and Blender add-on, against a recording HTTP server and the real Studio app."""

import ast
import base64
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
import time

from pydantic import ValidationError
import pytest
import uvicorn

from app.adapters.wiki_auth import WikiUser
from app.config import StudioSettings
from app.domain.models import ALL_API_TOKEN_SCOPES, MAX_THUMBNAIL_CHARS, ModelSubmission, SavedBuildPayload
from app.services.submission_services import _MAX_PREVIEW_BYTES
from test_model_submissions import CARD, FakeWikiEditor, auth_client, browser, pack, scene

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
CLI_PATH = SCRIPTS / "cli" / "sffwiki_studio_cli.py"
ADDON_PATH = SCRIPTS / "blender" / "sffwiki_studio_addon.py"
TOKEN = "sff_pat_" + "s3cr3t-" * 6 + "x"
GLB = b"glTF\x02\x00\x00\x00\r\n--not-a-boundary\r\n\x00\xff"
API = "/build-studio/api/studio"
MODEL = {
    "id": "rtx", "name": "RTX", "category": "gpu", "kind": "part", "wikiTitle": "RTX 문서", "source": "community",
    "owner": "Alice", "glbUrl": "/models/rtx.glb", "previewUrl": "/previews/rtx.webp",
    "dimensionsMm": [137.0, 304.0, 40.5], "mountInterface": "pcie.x16.v1", "requiredNodes": ["mate_primary"],
    "activeRevision": 2, "revisionCount": 2,
}


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cli = load(CLI_PATH)
addon = load(ADDON_PATH)


def validation(eligible=True):
    checks = [{"id": "datum", "label": "Datum", "severity": "pass", "detail": "ok"}]
    if not eligible:
        checks.append({"id": "nodes", "label": "Required nodes", "severity": "fail", "detail": "mate_primary missing"})
    return {
        "eligible": eligible, "verdict": "pass" if eligible else "fail", "category": "gpu", "wikiTitle": "RTX",
        "wikiExists": True, "specDimensionsMm": [137, 304, 40],
        "validation": {"checks": checks, "metrics": {"dimensionsMm": [137, 304.5, 40], "triangles": 1200}},
    }


def submission(status="draft"):
    return {"id": "abcdefgh12345678", "status": status, "previewUrl": "/build-studio/?preview=abcdefgh12345678",
            "category": "gpu", "wikiTitle": "RTX", "createdAt": "2026-01-01T00:00:00Z"}


def parse_form(request):
    """Decode a multipart body with the standard library's MIME parser."""
    head = f"Content-Type: {request['headers']['Content-Type']}\r\n\r\n".encode()
    message = BytesParser(policy=policy.HTTP).parsebytes(head + request["body"])
    assert message.is_multipart() and not message.defects
    fields, file = {}, None
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if part.get_filename() is None:
            fields[name] = part.get_payload(decode=True).decode()
        else:
            file = (name, part.get_filename(), part.get_content_type(), part.get_payload(decode=True))
    return fields, file


class Server:
    """Serves canned replies keyed by (method, path) and records every request."""

    def __init__(self):
        self.replies = {}
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append({"method": self.command, "path": self.path, "headers": self.headers,
                                       "body": body})
                status, payload, headers = outer.replies.get(
                    (self.command, self.path.split("?")[0]), (404, {"detail": "Not Found"}, {}))
                raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = do_DELETE = handle_any

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.httpd.server_port}"
        self.url = self.origin + "/build-studio"
        Thread(target=self.httpd.serve_forever, daemon=True).start()

    def reply(self, method, path, payload, status=200, headers=None):
        self.replies[method, path if path.startswith("/build-studio") else API + path] = (
            status, payload, headers or {})

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server(monkeypatch, tmp_path):
    instance = Server()
    monkeypatch.setenv("SFFWIKI_STUDIO_URL", instance.url)
    monkeypatch.setenv("SFFWIKI_TOKEN", TOKEN)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.chdir(tmp_path)
    yield instance
    instance.close()


@pytest.fixture
def run(capsys):
    def invoke(*args):
        code = cli.main([str(arg) for arg in args])
        out, err = capsys.readouterr()
        assert TOKEN not in out + err
        return code, out, err

    return invoke


@pytest.fixture
def glb(tmp_path):
    path = tmp_path / "card.glb"
    path.write_bytes(GLB)
    return path


# --- multipart ---------------------------------------------------------------------------------


@pytest.mark.parametrize("module", [cli, addon])
def test_multipart_round_trip(module):
    fields = {"wikiTitle": "한글\r\n문서", "draft": True, "autoApprove": False, "partId": None}
    body, content_type = module.encode_multipart(fields, "card.glb", GLB)
    decoded, file = parse_form({"headers": {"Content-Type": content_type}, "body": body})
    assert decoded == {"wikiTitle": "한글\r\n문서", "draft": "true", "autoApprove": "false"}
    assert file == ("file", "card.glb", "model/gltf-binary", GLB)
    boundary = content_type.partition("boundary=")[2].encode()
    assert body.startswith(b"--" + boundary + b"\r\n") and body.endswith(b"\r\n--" + boundary + b"--\r\n")


@pytest.mark.parametrize("module", [cli, addon])
def test_multipart_picks_a_boundary_absent_from_the_data(module, monkeypatch):
    class FakeUuid:
        def __init__(self, value):
            self.hex = value

    values = iter([FakeUuid("taken"), FakeUuid("free")])
    monkeypatch.setattr(module.uuid, "uuid4", lambda: next(values))
    _, content_type = module.encode_multipart({}, "a.glb", b"------sffwiki-taken\r\n")
    assert content_type.endswith("free")


@pytest.mark.parametrize("module", [cli, addon])
def test_multipart_rejects_unsafe_field_names(module):
    with pytest.raises(ValueError):
        module.encode_multipart({'a"\r\nX-Evil: 1': "x"}, "a.glb", b"")


@pytest.mark.parametrize("name, expected", [
    ("card.glb", "card.glb"),
    ("Card.GLB", "Card.glb"),
    ('../../e"vil\r\nX-Header: 1.glb', "e-vil-X-Header-1.glb"),
    ("C:\\models\\my card.glb", "my-card.glb"),
    ("그래픽카드.glb", "model.glb"),
    (".glb", "model.glb"),
])
def test_filenames_are_sanitized_to_what_the_server_accepts(name, expected):
    assert cli.sanitize_filename(name) == expected
    assert addon.glb_filename(name) == expected
    assert re.fullmatch(r"[A-Za-z0-9._-]+\.glb", expected)


# --- URLs --------------------------------------------------------------------------------------


@pytest.mark.parametrize("module", [cli, addon])
@pytest.mark.parametrize("url, expected", [
    ("/models/a b.glb", "https://sffwiki.org/build-studio/models/a%20b.glb"),
    ("/build-studio/?preview=abc", "https://sffwiki.org/build-studio/?preview=abc"),
    ("/build-studio-other/x", "https://sffwiki.org/build-studio/build-studio-other/x"),
    ("https://models.sffwiki.org/x%20y.glb", "https://models.sffwiki.org/x%20y.glb"),
])
def test_resolve_url(module, url, expected):
    assert module.resolve_url("https://sffwiki.org/build-studio", url) == expected


@pytest.mark.parametrize("module", [cli, addon])
@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "//evil.example/x", "https://", ""])
def test_resolve_url_rejects_other_schemes(module, url):
    with pytest.raises(module.StudioError):
        module.resolve_url("https://sffwiki.org/build-studio", url)


@pytest.mark.parametrize("module", [cli, addon])
@pytest.mark.parametrize("url", ["file:///tmp", "ftp://sffwiki.org", "https://user:pw@sffwiki.org", "https://a.b/?q=1"])
def test_invalid_base_urls(module, url):
    with pytest.raises(module.StudioError):
        module.normalize_base_url(url)


@pytest.mark.parametrize("module", [cli, addon])
def test_token_is_only_sent_over_https_or_loopback(module):
    with pytest.raises(module.StudioError) as caught:
        module.StudioClient("http://sffwiki.org/build-studio", TOKEN)
    assert TOKEN not in str(caught.value)
    module.StudioClient("http://localhost:8000", TOKEN)
    module.StudioClient("http://sffwiki.org/build-studio")


@pytest.mark.parametrize("module", [cli, addon])
def test_malformed_token_error_does_not_quote_it(module):
    with pytest.raises(module.StudioError) as caught:
        module.StudioClient("https://sffwiki.org", TOKEN + "\r\nX-Evil: 1")
    assert "sff_pat_" not in str(caught.value)


# --- CLI commands ------------------------------------------------------------------------------


def test_me_sends_bearer_token(server, run):
    server.reply("GET", "/me", {"authenticated": True, "username": "Alice", "canPublishImmediately": True,
                                "scopes": ["models:read"]})
    code, out, _ = run("me")
    assert code == 0 and "Alice" in out and "models:read" in out
    headers = server.requests[0]["headers"]
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert headers["User-Agent"].startswith("sffwiki-studio-cli/")


def test_flags_override_environment_and_work_after_the_command(server, run, monkeypatch):
    server.reply("GET", "/me", {"authenticated": True, "username": "Alice"})
    monkeypatch.setenv("SFFWIKI_STUDIO_URL", "http://127.0.0.1:1")
    for args in (["--url", server.url, "--token", "sff_upl_flag", "--json", "me"],
                 ["me", "--url", server.url, "--token", "sff_upl_flag", "--json"]):
        code, out, _ = run(*args)
        assert code == 0 and json.loads(out)["username"] == "Alice"
        assert server.requests[-1]["headers"]["Authorization"] == "Bearer sff_upl_flag"


def test_info_by_id_and_title(server, run):
    server.reply("GET", "/models/rtx", MODEL)
    server.reply("GET", "/asset-by-page", {"found": True, "id": "rtx"})
    code, out, _ = run("info", "rtx")
    assert code == 0 and "137 × 304 × 40.5 mm" in out and "pcie.x16.v1" in out
    assert len(server.requests) == 1

    # An unknown id falls back to a title lookup; --by-title skips the id lookup.
    for args in (["RTX 문서"], ["RTX 문서", "--by-title"]):
        assert run("info", *args)[0] == 0
    assert [request["path"].removeprefix(API) for request in server.requests[1:]] == [
        "/models/RTX%20%EB%AC%B8%EC%84%9C", "/asset-by-page?title=RTX+%EB%AC%B8%EC%84%9C", "/models/rtx",
        "/asset-by-page?title=RTX+%EB%AC%B8%EC%84%9C", "/models/rtx"]

    server.reply("GET", "/asset-by-page", {"found": False})
    code, _, err = run("info", "nope")
    assert code == 1 and "model_not_found" in err


def test_pull_downloads_the_model_without_the_token(server, run, tmp_path):
    server.reply("GET", "/models/rtx", MODEL)
    server.reply("GET", "/build-studio/models/rtx.glb", GLB)
    code, out, _ = run("pull", "rtx")
    assert code == 0 and "activeRevision: 2" in out and "mate_primary" in out
    assert (tmp_path / "rtx.glb").read_bytes() == GLB
    assert "Authorization" in server.requests[0]["headers"]
    assert "Authorization" not in server.requests[1]["headers"]

    # The default path never overwrites an edited model by accident.
    (tmp_path / "rtx.glb").write_bytes(b"my edits")
    assert run("pull", "rtx")[0] == 1
    assert (tmp_path / "rtx.glb").read_bytes() == b"my edits"
    assert run("pull", "rtx", "--force")[0] == 0
    code, out, _ = run("pull", "rtx", "-o", tmp_path / "sub" / "x.glb", "--json")
    assert code == 0 and json.loads(out)["model"]["glbUrl"] == server.url + "/models/rtx.glb"
    assert (tmp_path / "sub" / "x.glb").read_bytes() == GLB
    assert not list(tmp_path.rglob("*.part"))


def test_pull_radiator(server, run, tmp_path):
    server.reply("GET", "/models/aio", {**MODEL, "radiatorGlbUrl": "/build-studio/models/rad.glb",
                                        "radiatorActiveRevision": 4, "radiatorRevisionCount": 5})
    server.reply("GET", "/build-studio/models/rad.glb", GLB)
    code, out, _ = run("pull", "aio", "--radiator")
    assert code == 0 and "라디에이터 activeRevision: 4 (총 5개)" in out
    assert (tmp_path / "aio-radiator.glb").read_bytes() == GLB and not (tmp_path / "aio.glb").exists()

    server.reply("GET", "/models/rtx", MODEL)
    code, _, err = run("pull", "rtx", "--radiator")
    assert code == 1 and "no_glb" in err


def test_pull_unpack(server, run, tmp_path, monkeypatch):
    server.reply("GET", "/models/rtx", MODEL)
    server.reply("GET", "/build-studio/models/rtx.glb", GLB)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    code, _, err = run("pull", "rtx", "--unpack")
    assert code == 1 and "brew install meshoptimizer" in err and not (tmp_path / "rtx.glb").exists()

    commands = []

    def gltfpack(command, **kwargs):
        commands.append(command)
        assert Path(command[2]).read_bytes() == GLB
        Path(command[4]).write_bytes(GLB + b"unpacked")

    monkeypatch.setattr(cli.shutil, "which", lambda name: "/bin/gltfpack")
    monkeypatch.setattr(cli.subprocess, "run", gltfpack)
    assert run("pull", "rtx", "--unpack")[0] == 0
    assert (tmp_path / "rtx.glb").read_bytes() == GLB + b"unpacked"
    assert commands[0][0] == "/bin/gltfpack" and commands[0][5:] == ["-noq", "-kn", "-km", "-ke"]

    def broken(command, **kwargs):
        raise subprocess.CalledProcessError(1, command, stderr=b"bad mesh")

    monkeypatch.setattr(cli.subprocess, "run", broken)
    code, _, err = run("pull", "rtx", "--unpack", "--force")
    assert code == 1 and "bad mesh" in err
    assert (tmp_path / "rtx.glb").read_bytes() == GLB + b"unpacked"  # a failure keeps the old file


def test_pull_rejects_a_non_glb_response(server, run, tmp_path):
    server.reply("GET", "/models/rtx", MODEL)
    server.reply("GET", "/build-studio/models/rtx.glb", b"<html>")
    assert run("pull", "rtx")[0] == 1
    assert not (tmp_path / "rtx.glb").exists()


@pytest.mark.parametrize("module", [cli, addon])
def test_redirects_never_forward_the_token_or_replay_a_post(server, module):
    other = Server()
    try:
        server.reply("GET", "/models/rtx", b"", 302, {"Location": other.url + "/api/studio/models/rtx"})
        server.reply("POST", "/submissions", b"", 302, {"Location": other.url + "/api/studio/submissions"})
        other.reply("GET", "/models/rtx", MODEL)
        client = module.StudioClient(server.url, TOKEN)
        if module is cli:
            client.json("GET", "/models/rtx")
        else:
            client.get_model("rtx")
        assert "Authorization" in server.requests[0]["headers"]
        assert "Authorization" not in other.requests[0]["headers"]
        with pytest.raises(module.StudioError) as caught:
            if module is cli:
                client.json("POST", "/submissions", body={})
            else:
                client.submit("a.glb", GLB, {})
        assert caught.value.status == 302 and len(other.requests) == 1
    finally:
        other.close()


def test_convert(server, run, tmp_path):
    source = tmp_path / "part.stl"
    source.write_bytes(b"solid x")
    server.reply("POST", "/convert", GLB, headers={"X-Converted-From": ".stl", "X-Auto-Mate-Primary": "true"})
    code, out, _ = run("convert", source, "--category", "cooler", "--mount-interface", "cooler.cpu.v1")
    assert code == 0 and "X-Converted-From: .stl" in out and "X-Auto-Mate-Primary: true" in out
    assert (tmp_path / "part.glb").read_bytes() == GLB
    fields, file = parse_form(server.requests[0])
    assert fields == {"category": "cooler", "mountInterface": "cooler.cpu.v1"}
    assert file[1] == "part.stl" and file[3] == b"solid x"

    assert run("convert", source, "--category", "cooler", "-o", source)[0] == 1
    assert source.read_bytes() == b"solid x"


def test_convert_sends_a_lowercase_extension(server, run, tmp_path):
    source = tmp_path / "Part.BLEND"
    source.write_bytes(b"BLENDER")
    server.reply("POST", "/convert", GLB)
    assert run("convert", source, "--category", "cooler")[0] == 0
    assert parse_form(server.requests[0])[1][1] == "Part.blend"


def test_validate_exit_codes(server, run, glb):
    server.reply("POST", "/validate", validation())
    code, out, _ = run("validate", glb, "--category", "gpu", "--title", "RTX")
    assert code == 0 and "PASS" in out and "137 × 304.5 × 40 mm" in out
    assert parse_form(server.requests[0]) == (
        {"category": "gpu", "wikiTitle": "RTX"}, ("file", "card.glb", "model/gltf-binary", GLB))

    server.reply("POST", "/validate", validation(False))
    code, out, _ = run("validate", glb, "--category", "gpu")
    assert code == 2 and "[FAIL] Required nodes: mate_primary missing" in out
    code, out, _ = run("--json", "validate", glb, "--category", "gpu")
    assert code == 2 and json.loads(out) == validation(False)


def test_failed_requests_and_bad_usage_do_not_look_like_a_failed_validation(server, run, glb, capsys):
    server.reply("POST", "/validate", {"detail": "boom"}, 500)
    assert run("validate", glb, "--category", "gpu")[0] == 1
    assert run("validate", "missing.glb", "--category", "gpu")[0] == 1
    with pytest.raises(SystemExit) as caught:
        cli.main(["validate", str(glb), "--category", "toaster"])
    assert caught.value.code == 64
    with pytest.raises(SystemExit):
        cli.main(["me", TOKEN])
    assert TOKEN not in capsys.readouterr().err


def test_push_draft(server, run, glb):
    server.reply("POST", "/submissions", submission(), 201)
    code, out, _ = run("push", glb, "--category", "gpu", "--title", "RTX", "--draft", "--part-id", "rtx", "--update",
                       "--note", "수정", "--license", "CC0-1.0")
    assert code == 0 and "id: abcdefgh12345678" in out and "status: draft" in out
    assert f"previewUrl: {server.url}/?preview=abcdefgh12345678" in out
    assert parse_form(server.requests[0])[0] == {
        "category": "gpu", "wikiTitle": "RTX", "draft": "true", "partId": "rtx", "submissionType": "update",
        "note": "수정", "license": "CC0-1.0"}


def test_push_defaults(server, run, glb):
    server.reply("POST", "/submissions", submission("pending"), 201)
    code, out, _ = run("push", glb, "--category", "gpu", "--title", "RTX", "--json")
    assert code == 0 and json.loads(out)["previewUrl"] == f"{server.url}/?preview=abcdefgh12345678"
    assert parse_form(server.requests[0])[0] == {
        "category": "gpu", "wikiTitle": "RTX", "draft": "false", "license": "CC-BY-4.0"}
    with pytest.raises(SystemExit):
        run("push", glb, "--category", "gpu", "--title", "RTX", "--new", "--update")


WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(range(8))
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\xff\xd9"


@pytest.mark.parametrize("name, data, mime", [
    ("hero.webp", WEBP, "webp"), ("hero.jpg", JPEG, "jpeg"), ("hero.JPEG", JPEG, "jpeg"),
    ("mislabelled.webp", JPEG, "jpeg"),
])
def test_push_sends_the_preview_as_a_data_uri(server, run, glb, tmp_path, name, data, mime):
    preview = tmp_path / name
    preview.write_bytes(data)
    server.reply("POST", "/submissions", submission(), 201)
    code, _, _ = run("push", glb, "--category", "gpu", "--title", "RTX", "--draft", "--preview", preview)
    fields, file = parse_form(server.requests[0])
    assert code == 0 and file[3] == GLB
    assert fields["previewThumbnail"] == f"data:image/{mime};base64," + base64.b64encode(data).decode()
    assert SavedBuildPayload._validate_thumbnail(fields["previewThumbnail"])


@pytest.mark.parametrize("name, data, message", [
    ("hero.png", b"\x89PNG\r\n\x1a\n", "WebP 또는 JPEG"),
    ("hero.webp", b"\x89PNG\r\n\x1a\n", "WebP나 JPEG가 아닙니다"),
    ("hero.webp", b"RIFF\x10\x00\x00\x00WAVE", "WebP나 JPEG가 아닙니다"),
    ("hero.jpg", b"", "WebP나 JPEG가 아닙니다"),
    ("hero.webp", None, "파일을 읽을 수 없습니다"),
])
def test_push_rejects_an_unusable_preview_before_uploading(server, run, glb, tmp_path, name, data, message):
    preview = tmp_path / name
    if data is not None:
        preview.write_bytes(data)
    code, _, err = run("push", glb, "--category", "gpu", "--title", "RTX", "--preview", preview)
    assert code == 1 and message in err
    assert server.requests == []


def server_accepts_preview(value):
    try:
        ModelSubmission.__pydantic_validator__.validate_assignment(
            ModelSubmission.model_construct(), "previewThumbnail", value)
    except ValidationError:
        return False
    return True


@pytest.mark.parametrize("name, head, largest", [
    ("hero.webp", WEBP, 262_144),
    ("hero.jpg", JPEG, (MAX_THUMBNAIL_CHARS - len("data:image/jpeg;base64,")) // 4 * 3),
])
def test_push_preview_size_limit_matches_the_server(server, run, glb, tmp_path, name, head, largest):
    field, = [m for m in ModelSubmission.model_fields["previewThumbnail"].metadata if hasattr(m, "max_length")]
    assert (cli.MAX_PREVIEW_CHARS, cli.MAX_PREVIEW_BYTES) == (field.max_length, _MAX_PREVIEW_BYTES)
    assert cli.MAX_JPEG_PREVIEW_CHARS == MAX_THUMBNAIL_CHARS
    server.reply("POST", "/submissions", submission(), 201)
    preview = tmp_path / name
    push = ("--json", "push", glb, "--category", "gpu", "--title", "RTX", "--preview", preview)

    preview.write_bytes(head.ljust(largest, b"\0"))
    assert run(*push)[0] == 0
    sent = parse_form(server.requests[0])[0]["previewThumbnail"]
    assert len(sent) <= cli.MAX_PREVIEW_CHARS and server_accepts_preview(sent)
    too_large = head.ljust(largest + 1, b"\0")
    assert not server_accepts_preview(sent.partition(",")[0] + "," + base64.b64encode(too_large).decode())

    preview.write_bytes(too_large)
    code, out, _ = run(*push)
    error = json.loads(out)["error"]
    assert code == 1 and error["code"] == "preview_too_large" and f"{largest:,} bytes" in error["message"]
    assert len(server.requests) == 1


@pytest.mark.parametrize("submission_id", ["abcdefgh12345678", "-bcdefgh12345678", "--cdefgh12345678"])
def test_publish_and_discard(server, run, submission_id):
    server.reply("POST", f"/submissions/{submission_id}/publish", submission("approved"))
    server.reply("DELETE", f"/submissions/{submission_id}", {"deleted": True, "id": submission_id})
    code, out, _ = run("publish", submission_id, "--note", "완료")
    assert code == 0 and "status: approved" in out
    assert json.loads(server.requests[0]["body"]) == {"note": "완료"}
    assert run("publish", submission_id)[0] == 0
    assert json.loads(server.requests[1]["body"]) == {}
    code, out, _ = run("discard", submission_id)
    assert code == 0 and submission_id in out and server.requests[2]["method"] == "DELETE"


def test_mine(server, run):
    server.reply("GET", "/submissions/mine", {"items": [submission()], "total": 1, "limit": 20, "offset": 0})
    code, out, _ = run("mine", "--status", "draft")
    assert code == 0 and "abcdefgh12345678" in out
    assert server.requests[0]["path"] == API + "/submissions/mine?status=draft"


def test_revisions_and_rollback(server, run):
    revision = {"revision": 3, "author": "Alice", "createdAt": "2026-01-01", "active": True, "rolledBackFrom": 1}
    server.reply("GET", "/models/rtx/revisions", {"partId": "rtx", "activeRevision": 3, "revisions": [revision]})
    server.reply("POST", "/models/rtx/rollback", {"partId": "rtx", "revision": revision})
    code, out, _ = run("revisions", "rtx")
    assert code == 0 and "* r3" in out and "r1에서 복원" in out
    code, out, _ = run("rollback", "rtx", "--to", 1, "--note", "복원")
    assert code == 0 and "r3" in out
    assert json.loads(server.requests[1]["body"]) == {"targetRevision": 1, "note": "복원"}

    assert run("revisions", "rtx", "--slot", "radiator")[0] == 0
    assert run("rollback", "rtx", "--to", 1, "--slot", "radiator")[0] == 0
    assert server.requests[2]["path"].endswith("/models/rtx/revisions?slot=radiator")
    assert json.loads(server.requests[3]["body"]) == {"targetRevision": 1, "note": "", "assetSlot": "radiator"}


def test_delete(server, run):
    result = {"partId": "aio", "removedSlots": ["radiator"], "unlistedFromCatalog": True,
              "previousRevisions": {"radiator": 2}, "note": "중복"}
    server.reply("DELETE", "/models/aio", result)
    code, out, _ = run("delete", "aio", "--slot", "radiator", "--note", "중복")
    assert code == 0 and "radiator" in out and "공개 카탈로그에서 내렸습니다" in out
    code, out, _ = run("delete", "aio", "--json")
    assert code == 0 and json.loads(out) == result
    assert [request["path"].removeprefix(API) for request in server.requests] == [
        "/models/aio?slot=radiator&note=%EC%A4%91%EB%B3%B5", "/models/aio?slot=all"]
    server.reply("DELETE", "/models/aio", {**result, "unlistedFromCatalog": False})
    assert "공식 모델" in run("delete", "aio")[1]
    server.reply("DELETE", "/models/aio", {"detail": {"code": "not_model_owner", "message": "x"}}, status=403)
    code, _, err = run("delete", "aio")
    assert code == 1 and "not_model_owner" in err


def test_finishes(server, run, tmp_path):
    finishes = [{"id": "snow-white", "label": "Snow White", "albedoHex": "#f4f5f7"}]
    reply = {"partId": "y70", "finishes": finishes, "fixedParts": [], "defaultFinish": "snow-white", "source": "model"}
    palette_file = tmp_path / "finishes.json"
    palette_file.write_text(json.dumps(finishes), encoding="utf-8")

    server.reply("PUT", "/models/y70/finishes", reply)
    code, out, _ = run("finishes", "y70", "--file", palette_file)
    assert code == 0 and "색상 1종을 반영했습니다" in out and "Snow White" in out
    assert json.loads(server.requests[0]["body"]) == {"finishes": finishes}

    code, out, _ = run("finishes", "y70", "--clear", "--json")
    assert code == 0 and json.loads(out) == reply
    assert json.loads(server.requests[1]["body"]) == {"clear": True}

    server.reply("GET", "/models/y70", {**MODEL, "id": "y70", "category": "case", "finishes": finishes})
    code, out, _ = run("info", "y70")
    assert code == 0 and "색상 (1종): Snow White" in out


# --- CLI errors --------------------------------------------------------------------------------


@pytest.mark.parametrize("status, detail, expected", [
    (401, {"code": "invalid_token", "message": "토큰 오류"}, ["HTTP 401", "invalid_token", "토큰 오류", "SFFWIKI_TOKEN"]),
    (403, {"code": "insufficient_scope", "message": "권한 없음", "requiredScope": "models:submit"},
     ["HTTP 403", "insufficient_scope", "models:submit"]),
    (404, "submission not found", ["HTTP 404", "submission not found"]),
    (409, {"code": "not_a_draft", "message": "초안 아님"}, ["HTTP 409", "not_a_draft"]),
    (413, "GLB too large", ["HTTP 413", "GLB too large"]),
    (422, [{"loc": ["body", "note"], "msg": "too long", "type": "x"}], ["HTTP 422", "body.note: too long"]),
    (422, {"code": "glb_validation_failed", "validation": validation(False)["validation"]},
     ["glb_validation_failed", "[FAIL] Required nodes"]),
    (429, {"code": "render_rate_limited", "message": "느리게"}, ["HTTP 429", "느리게", "17초 후"]),
    (503, {"code": "wiki_unavailable", "message": "위키 장애"}, ["HTTP 503", "위키 장애"]),
])
def test_http_errors(server, run, status, detail, expected):
    headers = {"Retry-After": "17"} if status == 429 else {}
    server.reply("POST", "/submissions/abcdefgh/publish", {"detail": detail}, status, headers)
    code, out, err = run("publish", "abcdefgh")
    assert code == 1 and not out
    assert all(text in err for text in expected), err
    code, out, err = run("publish", "abcdefgh", "--json")
    assert code == 1 and not err
    error = json.loads(out)["error"]
    assert error["status"] == status and error["detail"] == detail


def test_non_json_and_connection_errors(server, run):
    server.reply("GET", "/me", b"<html>Bad gateway</html>", 502)
    code, _, err = run("me")
    assert code == 1 and "HTTP 502" in err and "<html>" not in err
    server.reply("GET", "/me", b"<html>ok</html>")
    code, _, err = run("me")
    assert code == 1 and "invalid_response" in err
    code, _, err = run("--url", "http://127.0.0.1:1", "me")
    assert code == 1 and "connection_failed" in err


def test_output_redacts_tokens_and_control_characters(server, run):
    server.reply("GET", "/me", {"authenticated": True, "username": f"A\x1b[31m{TOKEN}"})
    _, out, _ = run("me")
    assert "[REDACTED]" in out and "\x1b" not in out
    assert "[REDACTED]" in run("me", "--json")[1]
    server.reply("GET", "/me", {"detail": f"bad {TOKEN}"}, 401)
    assert "[REDACTED]" in run("me")[2]


def test_scripts_import_only_the_standard_library():
    for path in (CLI_PATH, ADDON_PATH):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                   for alias in node.names}
        modules |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        assert modules - {"bpy"} <= sys.stdlib_module_names
    assert CLI_PATH.stat().st_mode & 0o100


# --- the real app ------------------------------------------------------------------------------


@pytest.fixture
def live_studio(tmp_path, monkeypatch):
    """The real Studio API on a local port, with a token for a member account."""
    settings = StudioSettings(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "studio.db"), STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"), STUDIO_ADMIN_TOKEN="test-token",
        STUDIO_UPLOAD_RATE_LIMIT_PER_MIN=1000, STUDIO_AUTH_MISS_RATE_LIMIT_PER_MIN=1000,
        SFFWIKI_FILTER_API_URL=None, SFFWIKI_MEDIAWIKI_API_URL=None,
    )
    alice = WikiUser(True, "Alice", 1, ("*", "user"))
    client, auth = auth_client(settings, FakeWikiEditor(), alice=alice)
    auth.service_user = lambda username: alice
    with client:
        raw = client.post("/api/studio/tokens", headers=browser("alice"), json={
            "name": "CLI", "scopes": list(ALL_API_TOKEN_SCOPES)}).json()["token"]
        server = uvicorn.Server(uvicorn.Config(client.app, port=0, log_level="error", lifespan="off"))
        thread = Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        yield url, raw
        server.should_exit = True
        thread.join(10)


def test_cli_process_against_the_real_app(live_studio, tmp_path):
    url, raw = live_studio
    # The server only accepts a lowercase extension, so this also covers the CLI's renaming.
    good, bad = tmp_path / "Card.GLB", tmp_path / "bad.glb"
    good.write_bytes(pack(scene("gpu")))
    bad.write_bytes(b"not a glb")

    def studio(*args, expect=0):
        done = subprocess.run(
            [sys.executable, "-I", str(CLI_PATH), "--json", *map(str, args)], cwd=tmp_path, capture_output=True,
            encoding="utf-8", timeout=30,
            env={"SFFWIKI_STUDIO_URL": url, "SFFWIKI_TOKEN": raw, "NO_PROXY": "127.0.0.1", "PYTHONUTF8": "1"})
        assert done.returncode == expect, done.stdout + done.stderr
        assert raw not in done.stdout + done.stderr
        return json.loads(done.stdout)

    assert studio("me")["username"] == "Alice"
    assert studio("validate", good, "--category", "gpu", "--title", CARD)["eligible"] is True
    assert studio("validate", bad, "--category", "gpu", expect=2)["eligible"] is False

    model = studio("info", CARD)
    assert model["wikiTitle"] == CARD and model["requiredNodes"] == ["mate_primary"]
    assert studio("revisions", model["id"])["revisions"] == []

    draft = studio("push", good, "--category", "gpu", "--title", CARD, "--draft")
    assert draft["status"] == "draft" and draft["sourceChannel"] == "api_token"
    assert draft["fileName"] == "Card.glb"
    assert draft["previewUrl"] == f"{url}/build-studio/?preview={draft['id']}"
    assert [item["id"] for item in studio("mine", "--status", "draft")["items"]] == [draft["id"]]
    assert studio("discard", draft["id"])["deleted"] is True
    assert studio("publish", draft["id"], expect=1)["error"]["status"] == 404

    # The official model is protected, so a member's update waits for review.
    draft = studio("push", good, "--category", "gpu", "--title", CARD, "--draft")
    assert studio("publish", draft["id"], "--note", "update")["status"] == "pending"
    assert studio("rollback", model["id"], "--to", 1, expect=1)["error"]["code"] == "not_model_owner"


def test_addon_client_against_the_real_app(live_studio):
    url, raw = live_studio
    client = addon.StudioClient(url, raw)
    data = pack(scene("gpu"))
    verdict, eligible, lines = addon.format_validation(client.validate("card.glb", data, "gpu", CARD))
    assert eligible and verdict in ("pass", "warn") and lines
    record = client.submit("card.glb", data, addon.submission_fields("gpu", CARD))
    assert record["status"] == "draft"
    with pytest.raises(addon.StudioError) as caught:
        client.submit("card.glb", b"not a glb", addon.submission_fields("gpu", CARD))
    assert caught.value.code == "glb_validation_failed"


# --- Blender add-on helpers --------------------------------------------------------------------


def test_addon_loads_without_bpy_and_keeps_literal_bl_info():
    assert addon.bpy is None
    # Blender reads bl_info with ast.literal_eval, without running the file.
    tree = ast.parse(ADDON_PATH.read_text(encoding="utf-8"))
    info = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                and node.targets[0].id == "bl_info")
    assert info["blender"] == (4, 0, 0) and info["category"] == "Import-Export"


def test_categories_and_licenses_match_the_server():
    from typing import get_args

    from app.domain.models import AssetCategory
    from app.services.submission_services import LICENSES

    assert set(cli.CATEGORIES) == {item[0] for item in addon.CATEGORIES} == set(get_args(AssetCategory))
    assert set(cli.LICENSES) == {item[0] for item in addon.LICENSES} == LICENSES


@pytest.mark.parametrize("url, safe", [
    ("https://sffwiki.org/build-studio/?preview=abc", True),
    ("http://localhost:5173/?preview=abc", True),
    ("file:///etc/passwd", False),
    ("javascript:alert(1)", False),
    ("data:text/html,x", False),
    ("https:", False),
    ("https://sffwiki.org/\nx", False),
    ("//sffwiki.org", False),
    ("", False),
    (None, False),
])
def test_addon_preview_url_check(url, safe):
    assert addon.is_safe_url(url) is safe


def test_addon_upload_payload(server):
    server.reply("POST", "/submissions", submission(), 201)
    fields = addon.submission_fields("gpu", " RTX 문서 ", part_id=" rtx ", note="")
    addon.StudioClient(server.url, TOKEN).submit("그래픽카드", GLB, fields)
    request = server.requests[0]
    assert request["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert parse_form(request) == (
        {"category": "gpu", "wikiTitle": "RTX 문서", "draft": "true", "partId": "rtx", "license": "CC-BY-4.0"},
        ("file", "model.glb", "model/gltf-binary", GLB))
    with pytest.raises(addon.StudioError):
        addon.submission_fields("gpu", "  ")


def test_addon_download_and_errors(server):
    client = addon.StudioClient(server.url, TOKEN)
    server.reply("GET", "/build-studio/models/rtx.glb", GLB)
    assert client.download_glb("/models/rtx.glb") == GLB
    assert "Authorization" not in server.requests[0]["headers"]
    server.reply("GET", "/models/rtx", {"detail": {"code": "invalid_token", "message": f"bad {TOKEN}"}}, 401)
    with pytest.raises(addon.StudioError) as caught:
        client.get_model("rtx")
    assert caught.value.code == "invalid_token" and "HTTP 401" in str(caught.value)
    assert TOKEN not in str(caught.value)


def test_addon_redacts_nonstandard_tokens(server):
    server.reply("GET", "/models/rtx", {"detail": "bad custom-secret"}, 401)
    with pytest.raises(addon.StudioError) as caught:
        addon.StudioClient(server.url, "custom-secret").get_model("rtx")
    assert "custom-secret" not in str(caught.value) and "[REDACTED]" in str(caught.value)


def test_addon_validation_summary():
    verdict, eligible, lines = addon.format_validation(validation(False))
    assert (verdict, eligible) == ("fail", False)
    assert lines == ["치수: 137 × 304.5 × 40 mm", "[FAIL] Required nodes: mate_primary missing", "통과 1개 / 전체 2개"]
    assert addon.format_validation({}) == ("fail", False, ["통과 0개 / 전체 0개"])


def test_addon_export_options_follow_the_datum_contract():
    options = addon.export_options("/tmp/x.glb", True)
    assert options["export_format"] == "GLB" and options["use_selection"] is True
    assert options["export_yup"] and options["export_extras"] and options["export_apply"]
    assert options["export_lights"] is False and options["export_cameras"] is False


def test_addon_detects_required_nodes_renamed_by_blender():
    names = ["mate_primary.001", "Body.001", "socket_mobo_itx"]
    assert addon.renamed_nodes(names, ["mate_primary", "socket_mobo_itx"]) == ["mate_primary.001"]
    names = ["mate_primary", "socket_mobo_atx.002", "socket_mobo_itx"]
    assert addon.renamed_nodes(names, ["mate_primary", "socket_mobo_*"]) == ["socket_mobo_atx.002"]


def test_preview_error_redacts_json_escaped_token(run, glb, tmp_path):
    token = 'private"token'
    code, out, _ = run("--json", "--token", token, "push", glb, "--category", "gpu", "--title", "RTX",
                       "--preview", tmp_path / f"{token}.webp")
    assert code == 1 and "[REDACTED]" in json.loads(out)["error"]["message"]
    assert token not in json.loads(out)["error"]["message"]


def test_preview_read_is_bounded(monkeypatch):
    sizes = []

    class Reader(io.BytesIO):
        def read(self, size=-1):
            sizes.append(size)
            return super().read(size)

    monkeypatch.setattr(Path, "open", lambda self, mode: Reader(WEBP))
    assert cli.preview_data_uri(Path("huge.webp")).startswith("data:image/webp;")
    assert sizes == [cli.MAX_PREVIEW_BYTES + 1]
