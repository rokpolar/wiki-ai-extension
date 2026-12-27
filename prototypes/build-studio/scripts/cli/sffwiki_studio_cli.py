#!/usr/bin/env python3
"""SFFWiki 3D Build Studio 공식 CLI. 파일 하나로 동작하며 Python 3.11+ 표준 라이브러리만 사용한다.

    export SFFWIKI_TOKEN=...            # Build Studio에서 발급한 개인 API 토큰
    python3 sffwiki_studio_cli.py validate model.glb --category gpu --title "문서 제목"
    python3 sffwiki_studio_cli.py push model.glb --category gpu --title "문서 제목" --draft

종료 코드: 0 성공, 1 요청 실패, 2 validate 부적합(eligible=false), 64 잘못된 명령행 인자.
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Mapping
from http.client import HTTPException
from pathlib import Path
from typing import Any, NoReturn
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

VERSION = "1.0.0"
DEFAULT_URL = "https://sffwiki.org/build-studio"
DEFAULT_TIMEOUT = 120.0
CATEGORIES = ("case", "mobo", "gpu", "cooler", "aio", "aio_rad", "ram", "psu", "fan_top", "fan_rear")
SLOTS = ("primary", "radiator")  # an AIO part has a separate model and history for its radiator
LICENSES = ("CC-BY-4.0", "SFFWIKI-COMMUNITY", "CC0-1.0")
STATUSES = ("draft", "pending", "approved", "rejected")
PREVIEW_EXTENSIONS = (".webp", ".jpg", ".jpeg")
# Server limits for a submission preview (ModelSubmission.previewThumbnail): the whole data URI and the decoded
# image. JPEG previews still go through the smaller saved-build thumbnail check.
MAX_PREVIEW_CHARS = 350_100
MAX_PREVIEW_BYTES = 262_144
MAX_JPEG_PREVIEW_CHARS = 36_000
CONVERT_EXTENSIONS = (".blend", ".fbx", ".obj", ".stl", ".ply", ".gltf")

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INELIGIBLE = 2
EXIT_USAGE = 64  # argparse normally uses 2, which would look like a failed validation

_TOKEN_RE = re.compile(r"sff_(?:pat|upl)_[A-Za-z0-9_-]+")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_STATUS_HINTS = {
    401: "토큰을 확인하세요 (SFFWIKI_TOKEN). Build Studio의 API 토큰 화면에서 새로 발급할 수 있습니다.",
    413: "파일이 서버의 업로드 용량 제한을 넘었습니다.",
}


class StudioError(Exception):
    """A failure worth showing to the user, with the server's error code when there is one."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None,
                 detail: Any = None, retry_after: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.detail = detail
        self.retry_after = retry_after

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "code": self.code, "message": self.message,
                "detail": self.detail, "retryAfter": self.retry_after}


# --- pure helpers ------------------------------------------------------------------------------


def redact(text: str, token: str = "") -> str:
    if token:
        text = text.replace(token, "[REDACTED]")
    return _TOKEN_RE.sub("[REDACTED]", text)


def sanitize_filename(name: str, default: str = "model") -> str:
    """Reduce a name to what the server accepts: [A-Za-z0-9._-], no path, lowercase extension."""
    name = re.split(r"[\\/]", name)[-1]
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-") or default
    ext = re.sub(r"[^A-Za-z0-9]+", "", ext).lower()
    return f"{stem}.{ext}" if ext else stem


def encode_multipart(fields: Mapping[str, Any], file_name: str, data: bytes) -> tuple[bytes, str]:
    """Build a multipart/form-data body; returns (body, Content-Type). None fields are omitted."""
    parts: list[bytes] = []
    for key, value in fields.items():
        if value is None:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise ValueError(f"invalid form field name: {key!r}")
        text = ("true" if value else "false") if isinstance(value, bool) else str(value)
        parts.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode() + text.encode())
    safe_name = sanitize_filename(file_name)
    media_type = "model/gltf-binary" if safe_name.lower().endswith(".glb") else (
        mimetypes.guess_type(safe_name)[0] or "application/octet-stream")
    parts.append(
        f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
        f"Content-Type: {media_type}\r\n\r\n".encode() + data)
    return _multipart_body(parts)


def _multipart_body(parts: list[bytes]) -> tuple[bytes, str]:
    while True:
        boundary = f"----sffwiki-{uuid.uuid4().hex}"
        if not any(boundary.encode() in part for part in parts):
            break
    delimiter = f"--{boundary}\r\n".encode()
    body = b"".join(delimiter + part + b"\r\n" for part in parts) + f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def _is_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def normalize_base_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if not _is_http_url(url):
        raise StudioError("Studio URL은 http:// 또는 https:// 주소여야 합니다.")
    parts = urlsplit(url)
    if parts.username or parts.password or parts.query or parts.fragment:
        raise StudioError("Studio URL에는 계정 정보, 쿼리, 프래그먼트를 넣을 수 없습니다.")
    return url


def resolve_url(base_url: str, url: str) -> str:
    """Make a server-provided URL absolute.

    The API returns app-relative paths ("/models/x.glb") as well as paths that already include
    the app prefix ("/build-studio/?preview=...").
    """
    if not url or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", url) or url.startswith("//"):
        if not _is_http_url(url):
            raise StudioError(f"허용되지 않는 URL입니다: {url!r}")
        absolute = url
    else:
        parts = urlsplit(base_url)
        path = url if url.startswith("/") else "/" + url
        prefix = parts.path.rstrip("/")
        has_prefix = bool(prefix) and re.match(re.escape(prefix) + r"(?:[/?#]|$)", path)
        absolute = f"{parts.scheme}://{parts.netloc}" + (path if has_prefix else prefix + path)
    return quote(absolute, safe="%/:?#[]@!$&'()*+,;=~")


def _json_object(body: bytes) -> dict[str, Any] | None:
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def parse_http_error(status: int, body: bytes, retry_after: str | None = None) -> StudioError:
    """Turn a FastAPI error body (string, {code, message}, or validation list) into a StudioError."""
    detail = (_json_object(body) or {}).get("detail")
    code = None
    message = ""
    if isinstance(detail, dict):
        code = detail.get("code")
        message = str(detail.get("message") or "")
        if detail.get("requiredScope"):
            message += f" (필요한 스코프: {detail['requiredScope']})"
        validation = detail.get("validation")
        if isinstance(validation, dict):
            message = "\n".join([message or "GLB 검증을 통과하지 못했습니다.", *format_checks(validation)])
    elif isinstance(detail, list):
        message = "; ".join(
            f"{'.'.join(str(part) for part in item.get('loc', ()))}: {item.get('msg', '')}"
            for item in detail if isinstance(item, dict))
    elif isinstance(detail, str):
        message = detail
    message = message or _STATUS_HINTS.get(status) or "서버가 요청을 처리하지 못했습니다."
    return StudioError(message, status=status, code=code, detail=detail, retry_after=retry_after)


def format_checks(validation: Mapping[str, Any]) -> list[str]:
    """One line per check that did not simply pass."""
    return [f"  [{str(check.get('severity')).upper()}] {check.get('label')}: {check.get('detail')}"
            for check in validation.get("checks") or [] if check.get("severity") in ("warn", "fail")]


def format_dimensions(values: Any) -> str:
    return " × ".join("?" if v is None else f"{v:g}" for v in values) + " mm" if values else "-"


# --- HTTP --------------------------------------------------------------------------------------


class _SafeRedirects(HTTPRedirectHandler):
    """Follow redirects for downloads only: urllib would silently turn a redirected POST into a GET."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        downgrade = req.full_url.startswith("https:") and not newurl.startswith("https:")
        if req.get_method() != "GET" or downgrade:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class StudioClient:
    def __init__(self, base_url: str, token: str = "", timeout: float = DEFAULT_TIMEOUT):
        self.base_url = normalize_base_url(base_url)
        self.timeout = timeout
        self._token = token.strip()
        # Checked here because http.client would quote the whole header value in its own error.
        if self._token and not re.fullmatch(r"[\x21-\x7e]+", self._token):
            raise StudioError("API 토큰 형식이 올바르지 않습니다 (공백이나 제어 문자 포함).")
        parts = urlsplit(self.base_url)
        if self._token and parts.scheme == "http" and parts.hostname not in _LOOPBACK_HOSTS:
            raise StudioError("암호화되지 않은 http:// 주소로는 토큰을 보내지 않습니다. https://를 사용하세요.")
        self._opener = build_opener(_SafeRedirects)

    def _open(self, request: Request) -> tuple[bytes, Mapping[str, str]]:
        request.add_header("User-Agent", f"sffwiki-studio-cli/{VERSION}")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.read(), response.headers
        except HTTPError as exc:
            with exc:
                try:
                    body = exc.read()
                except (OSError, HTTPException):
                    body = b""
                raise parse_http_error(exc.code, body, exc.headers.get("Retry-After")) from None
        except (URLError, OSError, HTTPException) as exc:
            reason = getattr(exc, "reason", None) or exc
            large_upload = len(request.data or b"") > 1 << 20
            hint = " (파일이 업로드 용량 제한을 넘으면 서버가 연결을 끊을 수 있습니다)" if large_upload else ""
            raise StudioError(f"서버에 연결하지 못했습니다: {reason}{hint}", code="connection_failed") from None

    def request(self, method: str, path: str, *, query: Mapping[str, Any] | None = None,
                body: Any = None, upload: tuple[Mapping[str, Any], Path] | None = None,
                ) -> tuple[bytes, Mapping[str, str]]:
        url = f"{self.base_url}/api/studio{path}"
        params = {key: value for key, value in (query or {}).items() if value is not None}
        if params:
            url += "?" + urlencode(params)
        headers = {"Accept": "application/json"}
        data = None
        if upload:
            fields, file = upload
            data, headers["Content-Type"] = encode_multipart(fields, file.name, read_file(file))
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        request = Request(url, data=data, headers=headers, method=method)
        if self._token:
            # Unredirected: urllib must not forward the token to the CDN a download redirects to.
            request.add_unredirected_header("Authorization", f"Bearer {self._token}")
        return self._open(request)

    def json(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        raw, _ = self.request(method, path, **kwargs)
        result = _json_object(raw)
        if result is None:
            raise StudioError("서버 응답이 올바른 JSON이 아닙니다. --url 값을 확인하세요.", code="invalid_response")
        return result

    def download_glb(self, url: str) -> bytes:
        """Fetch a published model. These are public, so the token is never sent."""
        data, _ = self._open(Request(resolve_url(self.base_url, url)))
        return require_glb(data)


def require_glb(data: bytes) -> bytes:
    if data[:4] != b"glTF":
        raise StudioError("서버가 보낸 파일이 GLB가 아닙니다.", code="invalid_response")
    return data


# --- files -------------------------------------------------------------------------------------


def read_file(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise StudioError(f"파일을 읽을 수 없습니다: {path} ({exc.strerror})") from None


def check_output(path: Path, *, explicit: bool, force: bool) -> None:
    """Only overwrite a file the user named with -o (or allowed with --force)."""
    if path.is_dir():
        raise StudioError(f"출력 경로가 폴더입니다: {path}")
    if path.exists() and not (explicit or force):
        raise StudioError(f"파일이 이미 있습니다: {path} (-o로 경로를 지정하거나 --force를 사용하세요)")


def write_file(path: Path, data: bytes) -> None:
    """Write through a temporary file so a failure never leaves a truncated model behind."""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise StudioError(f"파일을 저장할 수 없습니다: {path} ({exc.strerror})") from None


def unpack_glb(data: bytes) -> bytes:
    """Undo Meshopt compression and quantization, keeping the nodes, materials and extras Studio relies on."""
    executable = shutil.which("gltfpack")
    if not executable:
        raise StudioError("--unpack에는 gltfpack이 필요합니다. 설치: brew install meshoptimizer "
                          "(또는 npm install -g gltfpack)", code="gltfpack_missing")
    try:
        with tempfile.TemporaryDirectory(prefix="sffwiki-unpack-") as directory:
            source, output = Path(directory) / "in.glb", Path(directory) / "out.glb"
            source.write_bytes(data)
            subprocess.run([executable, "-i", str(source), "-o", str(output), "-noq", "-kn", "-km", "-ke"],
                           check=True, timeout=120, capture_output=True)
            unpacked = output.read_bytes()
    except (OSError, subprocess.SubprocessError) as exc:
        reason = (getattr(exc, "stderr", None) or b"").decode(errors="replace").strip() or str(exc)
        raise StudioError(f"gltfpack으로 압축을 풀지 못했습니다: {reason}", code="unpack_failed") from None
    if unpacked[:4] != b"glTF":
        raise StudioError("gltfpack 출력이 GLB가 아닙니다.", code="unpack_failed")
    return unpacked


def require_extension(path: Path, allowed: tuple[str, ...], hint: str) -> None:
    if path.suffix.lower() not in allowed:
        raise StudioError(f"지원하지 않는 파일 형식입니다: {path.name}. {hint}")


def preview_data_uri(path: Path) -> str:
    """Encode a thumbnail the way the server expects it; the MIME type follows the file's content."""
    require_extension(path, PREVIEW_EXTENSIONS, "미리보기는 WebP 또는 JPEG만 지원합니다.")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_PREVIEW_BYTES + 1)
    except OSError as exc:
        raise StudioError(f"파일을 읽을 수 없습니다: {path} ({exc.strerror})") from None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        prefix, max_chars = "data:image/webp;base64,", MAX_PREVIEW_CHARS
    elif data[:3] == b"\xff\xd8\xff":
        prefix, max_chars = "data:image/jpeg;base64,", MAX_JPEG_PREVIEW_CHARS
    else:
        raise StudioError(f"미리보기 파일의 내용이 WebP나 JPEG가 아닙니다: {path.name}", code="invalid_preview")
    max_bytes = min(MAX_PREVIEW_BYTES, (max_chars - len(prefix)) // 4 * 3)
    if len(data) > max_bytes:
        raise StudioError(
            f"미리보기 이미지가 너무 큽니다: {path.name} (최대 {max_bytes:,} bytes). "
            "해상도나 품질을 낮추거나 WebP로 다시 저장하세요 (예: 800×600 WebP).", code="preview_too_large")
    return prefix + base64.b64encode(data).decode("ascii")


# --- commands ----------------------------------------------------------------------------------
# Each returns (exit code, JSON payload, human-readable lines).

Result = tuple[int, dict[str, Any], list[str]]


def _segment(value: str) -> str:
    return quote(value, safe="")


def cmd_me(client: StudioClient, args: argparse.Namespace) -> Result:
    me = client.json("GET", "/me")
    if not me.get("authenticated"):
        return EXIT_OK, me, [f"로그인되지 않음 ({me.get('reason') or 'login_required'})"]
    lines = [f"계정: {me.get('username')}", f"즉시 게시: {'가능' if me.get('canPublishImmediately') else '불가 (검수 대기열)'}"]
    if me.get("scopes"):
        lines.append("스코프: " + ", ".join(me["scopes"]))
    if me.get("reason"):
        lines.append(f"상태: {me['reason']}")
    return EXIT_OK, me, lines


def _model_lines(model: Mapping[str, Any]) -> list[str]:
    lines = [
        f"{model.get('id')} / {model.get('name')} [{model.get('category')}]",
        f"위키 문서: {model.get('wikiTitle') or '-'}",
        f"치수: {format_dimensions(model.get('dimensionsMm'))}",
        f"mountInterface: {model.get('mountInterface') or '-'}",
        f"requiredNodes: {', '.join(model.get('requiredNodes') or []) or '-'}",
        f"activeRevision: {model.get('activeRevision') or '-'} (총 {model.get('revisionCount', 0)}개)",
        f"출처: {model.get('source')} / 소유자: {model.get('owner') or '-'}",
        f"GLB: {model.get('glbUrl') or '-'}",
    ]
    if model.get("radiatorGlbUrl"):
        lines += [f"라디에이터 GLB: {model['radiatorGlbUrl']}",
                  f"라디에이터 activeRevision: {model.get('radiatorActiveRevision') or '-'} "
                  f"(총 {model.get('radiatorRevisionCount') or 0}개)"]
    if model.get("finishes"):
        labels = ", ".join(str(f.get("label") or f.get("id") or "") for f in model["finishes"])
        lines.append(f"색상 ({len(model['finishes'])}종): {labels}")
    return lines


def _absolute_model(client: StudioClient, model: dict[str, Any]) -> dict[str, Any]:
    return {**model, **{key: resolve_url(client.base_url, model[key])
                        for key in ("glbUrl", "radiatorGlbUrl", "previewUrl") if model.get(key)}}


def _model_by_title(client: StudioClient, title: str) -> dict[str, Any] | None:
    asset = client.json("GET", "/asset-by-page", query={"title": title})
    if not asset.get("found") or not asset.get("id"):
        return None
    return client.json("GET", f"/models/{_segment(asset['id'])}")


def cmd_info(client: StudioClient, args: argparse.Namespace) -> Result:
    model = None
    if not args.by_title:
        try:
            model = client.json("GET", f"/models/{_segment(args.model)}")
        except StudioError as exc:
            if exc.status != 404:
                raise
    model = model or _model_by_title(client, args.model)
    if model is None:
        raise StudioError(f"모델을 찾을 수 없습니다: {args.model}", status=404, code="model_not_found")
    model = _absolute_model(client, model)
    return EXIT_OK, model, _model_lines(model)


def cmd_pull(client: StudioClient, args: argparse.Namespace) -> Result:
    output = args.output or Path(sanitize_filename(args.part_id + ("-radiator.glb" if args.radiator else ".glb")))
    check_output(output, explicit=args.output is not None, force=args.force)
    model = _absolute_model(client, client.json("GET", f"/models/{_segment(args.part_id)}"))
    url = model.get("radiatorGlbUrl" if args.radiator else "glbUrl")
    if not url:
        missing = "라디에이터 모델" if args.radiator else "3D 모델"
        raise StudioError(f"이 부품에는 아직 {missing}이 없습니다.", code="no_glb")
    data = client.download_glb(url)
    if args.unpack:
        data = unpack_glb(data)
    write_file(output, data)
    return (EXIT_OK, {"model": model, "output": str(output), "bytes": len(data)},
            [*_model_lines(model), f"저장: {output} ({len(data):,} bytes)"])


def cmd_convert(client: StudioClient, args: argparse.Namespace) -> Result:
    require_extension(args.file, CONVERT_EXTENSIONS, "지원 형식: " + ", ".join(CONVERT_EXTENSIONS))
    output = args.output or Path(args.file.stem + ".glb")
    if output.resolve() == args.file.resolve():
        raise StudioError("출력 경로가 원본 파일과 같습니다.")
    check_output(output, explicit=args.output is not None, force=args.force)
    data, headers = client.request("POST", "/convert", upload=(
        {"category": args.category, "mountInterface": args.mount_interface}, args.file))
    write_file(output, require_glb(data))
    converted_from = headers.get("X-Converted-From")
    auto_mate = headers.get("X-Auto-Mate-Primary")
    return (EXIT_OK, {"output": str(output), "bytes": len(data), "convertedFrom": converted_from,
                      "autoMatePrimary": auto_mate == "true"},
            [f"저장: {output} ({len(data):,} bytes)", f"X-Converted-From: {converted_from}",
             f"X-Auto-Mate-Primary: {auto_mate}"])


def _glb_fields(args: argparse.Namespace) -> dict[str, Any]:
    require_extension(args.file, (".glb",), "먼저 convert로 변환하세요.")
    return {"category": args.category, "wikiTitle": args.title}


def cmd_validate(client: StudioClient, args: argparse.Namespace) -> Result:
    fields = _glb_fields(args)
    result = client.json("POST", "/validate", upload=(fields, args.file))
    eligible = result.get("eligible") is True
    return EXIT_OK if eligible else EXIT_INELIGIBLE, result, _validation_lines(result, eligible)


def _validation_lines(result: Mapping[str, Any], eligible: bool) -> list[str]:
    validation = result.get("validation") or {}
    metrics = validation.get("metrics") or {}
    lines = [
        f"판정: {str(result.get('verdict')).upper()} ({'제출 가능' if eligible else '제출 불가'})",
        f"치수: {format_dimensions(metrics.get('dimensionsMm'))}"
        f" / 문서 치수: {format_dimensions(result.get('specDimensionsMm'))}",
        f"삼각형: {metrics.get('triangles', 0):,}",
    ]
    if result.get("wikiTitle"):
        exists = {True: "있음", False: "없음"}.get(result.get("wikiExists"), "확인 불가")
        lines.append(f"위키 문서: {result['wikiTitle']} ({exists})")
    issues = format_checks(validation)
    lines += ["문제:", *issues] if issues else ["문제: 없음"]
    return lines


def _submission_result(client: StudioClient, record: dict[str, Any]) -> Result:
    record = dict(record)
    if record.get("previewUrl"):
        record["previewUrl"] = resolve_url(client.base_url, record["previewUrl"])
    status = record.get("status")
    lines = [f"id: {record.get('id')}", f"status: {status}", f"previewUrl: {record.get('previewUrl') or '-'}"]
    if status == "draft":
        lines.append(f"초안입니다. 3D 프리뷰를 확인한 뒤 게시하세요: publish {record.get('id')}")
    elif status == "pending":
        lines.append("검수 대기열에 등록되었습니다. 관리자 승인 후 공개됩니다.")
    elif status == "approved":
        lines.append("게시되었습니다.")
    return EXIT_OK, record, lines


def cmd_push(client: StudioClient, args: argparse.Namespace) -> Result:
    fields = _glb_fields(args)
    preview = preview_data_uri(args.preview) if args.preview else None
    record = client.json("POST", "/submissions", upload=({
        **fields,
        "draft": args.draft,
        "partId": args.part_id,
        "submissionType": args.submission_type,
        "note": args.note,
        "license": args.license,
        "previewThumbnail": preview,
    }, args.file))
    return _submission_result(client, record)


def cmd_publish(client: StudioClient, args: argparse.Namespace) -> Result:
    body = {} if args.note is None else {"note": args.note}
    return _submission_result(
        client, client.json("POST", f"/submissions/{_segment(args.submission_id)}/publish", body=body))


def cmd_discard(client: StudioClient, args: argparse.Namespace) -> Result:
    result = client.json("DELETE", f"/submissions/{_segment(args.submission_id)}")
    return EXIT_OK, result, [f"초안을 삭제했습니다: {result.get('id')}"]


def cmd_mine(client: StudioClient, args: argparse.Namespace) -> Result:
    result = client.json("GET", "/submissions/mine", query={
        "status": args.status, "limit": args.limit, "offset": args.offset})
    items = result.get("items") or []
    lines = [f"{item.get('id')}  {item.get('status'):<8}  {item.get('category'):<8}  "
             f"{item.get('wikiTitle')}  {item.get('createdAt')}" for item in items]
    return EXIT_OK, result, [*lines, f"{len(items)}개 표시 / 총 {result.get('total', len(items))}개"]


def cmd_revisions(client: StudioClient, args: argparse.Namespace) -> Result:
    query = {"slot": args.slot} if args.slot != SLOTS[0] else None
    result = client.json("GET", f"/models/{_segment(args.part_id)}/revisions", query=query)
    lines = []
    for rev in result.get("revisions") or []:
        origin = f"  (r{rev['rolledBackFrom']}에서 복원)" if rev.get("rolledBackFrom") else ""
        note = f"  {rev['note']}" if rev.get("note") else ""
        lines.append(f"{'*' if rev.get('active') else ' '} r{rev.get('revision')}  {rev.get('createdAt')}  "
                     f"{rev.get('author')}{origin}{note}")
    return EXIT_OK, result, lines or ["버전 기록이 없습니다."]


def cmd_rollback(client: StudioClient, args: argparse.Namespace) -> Result:
    body = {"targetRevision": args.to, "note": args.note or ""}
    if args.slot != SLOTS[0]:
        body["assetSlot"] = args.slot
    result = client.json("POST", f"/models/{_segment(args.part_id)}/rollback", body=body)
    revision = result.get("revision") or {}
    return EXIT_OK, result, [f"{result.get('partId')}: r{args.to} 내용을 r{revision.get('revision')}(으)로 다시 게시했습니다."]


def cmd_delete(client: StudioClient, args: argparse.Namespace) -> Result:
    query = {"slot": args.slot, **({"note": args.note} if args.note else {})}
    result = client.json("DELETE", f"/models/{_segment(args.part_id)}", query=query)
    removed = ", ".join(result.get("removedSlots") or [])
    state = ("공개 카탈로그에서 내렸습니다." if result.get("unlistedFromCatalog")
             else "커뮤니티 모델을 내렸고, 원래의 공식 모델이 다시 제공됩니다.")
    return EXIT_OK, result, [f"{result.get('partId')} ({removed}): {state}",
                             "위키 문서, 모델 파일, 버전 기록은 유지됩니다."]


def cmd_finishes(client: StudioClient, args: argparse.Namespace) -> Result:
    if args.clear:
        body: dict[str, Any] = {"clear": True}
    else:
        raw = read_file(args.file)
        try:
            loaded = json.loads(raw)
        except ValueError as exc:
            raise StudioError(f"JSON 파일을 파싱할 수 없습니다: {args.file} ({exc})") from None
        if isinstance(loaded, list):
            body = {"finishes": loaded}
        elif isinstance(loaded, dict):
            body = {
                "finishes": loaded.get("finishes") or [],
                "fixedParts": loaded.get("fixedParts") or [],
            }
        else:
            raise StudioError("색상 JSON은 finishes 배열 또는 {finishes, fixedParts} 객체여야 합니다.")
    result = client.json("PUT", f"/models/{_segment(args.part_id)}/finishes", body=body)
    finishes = result.get("finishes") or []
    labels = ", ".join(str(f.get("label") or f.get("id") or "") for f in finishes)
    action = "커스텀 색상 오버라이드를 해제했습니다." if args.clear else f"색상 {len(finishes)}종을 반영했습니다."
    return EXIT_OK, result, [f"{result.get('partId')}: {action}", f"적용 색상 ({result.get('source')}): {labels}"]


# --- command line ------------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {redact(message)}\n")


def _add_common(parser: argparse.ArgumentParser) -> None:
    # Accepted both before and after the subcommand; SUPPRESS keeps one from resetting the other.
    group = parser.add_argument_group("공통 옵션")
    group.add_argument("--url", default=argparse.SUPPRESS,
                       help=f"Studio 주소 (환경 변수 SFFWIKI_STUDIO_URL, 기본 {DEFAULT_URL})")
    group.add_argument("--token", default=argparse.SUPPRESS,
                       help="API 토큰. 셸 기록에 남지 않도록 환경 변수 SFFWIKI_TOKEN을 권장")
    group.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                       help="결과와 오류를 JSON으로 stdout에 출력")
    group.add_argument("--timeout", type=float, default=argparse.SUPPRESS,
                       help=f"요청 제한 시간(초, 기본 {DEFAULT_TIMEOUT:g})")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="sffwiki_studio_cli.py", description="SFFWiki 3D Build Studio 공식 CLI", allow_abbrev=False,
        epilog="종료 코드: 0 성공, 1 요청 실패, 2 validate 부적합, 64 잘못된 인자")
    parser.add_argument("--version", action="version", version=VERSION)
    _add_common(parser)
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    def command(name: str, handler, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        _add_common(sub)
        sub.set_defaults(handler=handler)
        return sub

    def output_options(sub: argparse.ArgumentParser, default: str) -> None:
        sub.add_argument("-o", "--output", type=Path, help=f"저장 경로 (기본 {default}, 지정하면 덮어씀)")
        sub.add_argument("--force", action="store_true", help="기본 경로에 파일이 있어도 덮어씀")

    command("me", cmd_me, "현재 토큰의 계정과 권한 확인")

    sub = command("info", cmd_info, "모델 정보 조회")
    sub.add_argument("model", metavar="part_id_or_title")
    sub.add_argument("--by-title", action="store_true", help="part_id 조회를 건너뛰고 위키 문서 제목으로 찾기")

    sub = command("pull", cmd_pull, "게시된 모델의 GLB 다운로드")
    sub.add_argument("part_id")
    sub.add_argument("--radiator", action="store_true",
                     help="AIO의 라디에이터 모델 받기 (기본 파일명 <part_id>-radiator.glb)")
    sub.add_argument("--unpack", action="store_true",
                     help="Meshopt 압축을 풀어 Blender 등에서 바로 열 수 있게 저장 (gltfpack 필요)")
    output_options(sub, "<part_id>.glb")

    sub = command("convert", cmd_convert, "모델링 파일을 GLB로 변환")
    sub.add_argument("file", type=Path)
    sub.add_argument("--category", required=True, choices=CATEGORIES)
    sub.add_argument("--mount-interface")
    output_options(sub, "<stem>.glb")

    sub = command("validate", cmd_validate, "저장 없이 GLB 검수 (부적합이면 종료 코드 2)")
    sub.add_argument("file", type=Path)
    sub.add_argument("--category", required=True, choices=CATEGORIES)
    sub.add_argument("--title", help="치수를 대조할 위키 문서 제목")

    sub = command("push", cmd_push, "GLB 제출")
    sub.add_argument("file", type=Path)
    sub.add_argument("--category", required=True, choices=CATEGORIES)
    sub.add_argument("--title", required=True, help="연결할 위키 문서 제목")
    sub.add_argument("--draft", action="store_true", help="게시하지 않고 비공개 초안으로 저장")
    sub.add_argument("--preview", type=Path, metavar="IMAGE", help="카탈로그 미리보기 이미지 (WebP 256 KiB, JPEG 약 26 KiB 이하)")
    sub.add_argument("--part-id")
    kind = sub.add_mutually_exclusive_group()
    kind.add_argument("--update", dest="submission_type", action="store_const", const="update", help="기존 모델 수정")
    kind.add_argument("--new", dest="submission_type", action="store_const", const="new", help="신규 모델")
    sub.add_argument("--note")
    sub.add_argument("--license", default=LICENSES[0], choices=LICENSES)

    sub = command("publish", cmd_publish, "초안 게시")
    sub.add_argument("submission_id", type=str.strip)
    sub.add_argument("--note")

    sub = command("discard", cmd_discard, "초안 삭제")
    sub.add_argument("submission_id", type=str.strip)

    sub = command("mine", cmd_mine, "내 제출 목록")
    sub.add_argument("--status", choices=STATUSES)
    sub.add_argument("--limit", type=int, help="최대 50 (기본 20)")
    sub.add_argument("--offset", type=int)

    def slot_option(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--slot", choices=SLOTS, default=SLOTS[0], help="AIO 라디에이터의 기록은 radiator (기본 primary)")

    sub = command("revisions", cmd_revisions, "모델 버전 기록")
    sub.add_argument("part_id")
    slot_option(sub)

    sub = command("rollback", cmd_rollback, "이전 버전으로 되돌리기")
    sub.add_argument("part_id")
    sub.add_argument("--to", type=int, required=True, metavar="REVISION")
    sub.add_argument("--note")
    slot_option(sub)

    sub = command("delete", cmd_delete, "게시된 모델을 공개 카탈로그에서 내리기 (위키 문서와 버전 기록은 유지)")
    sub.add_argument("part_id")
    sub.add_argument("--slot", choices=("all", *SLOTS), default="all",
                     help="AIO에서 워터블록만은 primary, 라디에이터만은 radiator (기본 all)")
    sub.add_argument("--note")

    sub = command("finishes", cmd_finishes, "게시된 케이스의 커스텀/투톤 색상 팔레트 설정 또는 해제")
    sub.add_argument("part_id")
    mode = sub.add_mutually_exclusive_group(required=True)
    mode.add_argument("--file", type=Path, help="finishes 배열 또는 {finishes, fixedParts} JSON 파일")
    mode.add_argument("--clear", action="store_true", help="API 색상 오버라이드를 해제하고 GLB/위키 기본값 복원")
    return parser


def _protect_submission_ids(argv: list[str]) -> list[str]:
    """Submission ids are random base64url, so some start with "-" and would parse as options.

    argparse treats an argument with a leading space as positional; the id's ``type`` strips it again.
    """
    if not {"publish", "discard"} & set(argv):
        return argv
    return [" " + arg if re.fullmatch(r"-[A-Za-z0-9_-]{15}", arg) else arg for arg in argv]


def _json_output(value: Any, token: str) -> str:
    # Token characters such as quotes and backslashes are escaped on the wire.
    encoded_token = json.dumps(token, ensure_ascii=False)[1:-1]
    return redact(json.dumps(value, ensure_ascii=False, indent=2), encoded_token)


def _report_error(error: StudioError, as_json: bool, token: str) -> None:
    if as_json:
        print(_json_output({"error": error.as_dict()}, token))
        return
    label = " ".join(str(part) for part in (error.status and f"HTTP {error.status}", error.code) if part)
    text = f"오류{f' [{label}]' if label else ''}: {error.message}"
    if error.status in _STATUS_HINTS and _STATUS_HINTS[error.status] not in text:
        text += f"\n{_STATUS_HINTS[error.status]}"
    if error.retry_after:
        text += f"\n{error.retry_after}초 후 다시 시도하세요."
    print(_CONTROL_RE.sub("", redact(text, token)), file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")  # legacy Windows consoles
    args = build_parser().parse_args(_protect_submission_ids(sys.argv[1:] if argv is None else argv))
    as_json = getattr(args, "json", False)
    token = (getattr(args, "token", None) or os.environ.get("SFFWIKI_TOKEN") or "").strip()
    try:
        client = StudioClient(
            getattr(args, "url", None) or os.environ.get("SFFWIKI_STUDIO_URL") or DEFAULT_URL,
            token, getattr(args, "timeout", DEFAULT_TIMEOUT))
        exit_code, payload, lines = args.handler(client, args)
    except StudioError as exc:
        _report_error(exc, as_json, token)
        return EXIT_ERROR
    except KeyboardInterrupt:
        return 130
    if as_json:
        print(_json_output(payload, token))
    else:
        # Server text (titles, notes) is untrusted: drop terminal control characters.
        print(_CONTROL_RE.sub("", redact("\n".join(lines), token)))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
