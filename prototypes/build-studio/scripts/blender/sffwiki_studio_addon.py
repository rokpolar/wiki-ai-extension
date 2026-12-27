"""SFFWiki 3D Build Studio 공식 Blender 4.x 애드온 (파일 하나로 설치).

편집 > 환경설정 > 애드온 > 디스크에서 설치로 이 파일을 고른 뒤, 3D 뷰포트에서 N을 눌러
"SFFWiki Studio" 탭을 연다. HTTP 관련 함수는 bpy 없이도 import하고 테스트할 수 있다.
"""

import fnmatch
import json
import os
import re
import tempfile
import uuid
import webbrowser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    import bpy
except ImportError:
    bpy = None

bl_info = {
    "name": "SFFWiki Studio",
    "author": "SFFWiki",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "3D Viewport > Sidebar (N) > SFFWiki Studio",
    "description": "Pull, validate, and upload SFFWiki 3D Build Studio models",
    "doc_url": "https://sffwiki.org/build-studio/",
    "category": "Import-Export",
}

DEFAULT_URL = "https://sffwiki.org/build-studio"
TIMEOUT_SEC = 120
CATEGORIES = (
    ("case", "케이스", ""),
    ("mobo", "메인보드", ""),
    ("gpu", "그래픽카드", ""),
    ("cooler", "CPU 공랭 쿨러", ""),
    ("aio", "일체형 수냉", ""),
    ("aio_rad", "AIO 라디에이터", ""),
    ("ram", "메모리", ""),
    ("psu", "파워", ""),
    ("fan_top", "시스템 팬 (상단)", ""),
    ("fan_rear", "시스템 팬 (후면)", ""),
)
LICENSES = (
    ("CC-BY-4.0", "CC BY 4.0", ""),
    ("SFFWIKI-COMMUNITY", "SFFWiki Community", ""),
    ("CC0-1.0", "CC0 1.0", ""),
)
_TOKEN_RE = re.compile(r"sff_(?:pat|upl)_[A-Za-z0-9_-]+")
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class StudioError(Exception):
    def __init__(self, message, status=None, code=None):
        super().__init__(message)
        self.status = status
        self.code = code


# --- pure helpers (no bpy) ---------------------------------------------------------------------


def redact(text, token=""):
    if token:
        text = text.replace(token, "[REDACTED]")
    return _TOKEN_RE.sub("[REDACTED]", text)


def is_safe_url(url):
    """True only for absolute http(s) URLs. The preview URL is stored in the .blend, so don't trust it."""
    if not isinstance(url, str) or re.search(r"[\x00-\x20\x7f\\]", url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def normalize_base_url(url):
    url = (url or "").strip().rstrip("/") or DEFAULT_URL
    parts = urlsplit(url) if is_safe_url(url) else None
    if parts is None or parts.username or parts.password or parts.query or parts.fragment:
        raise StudioError("Studio URL은 http:// 또는 https:// 주소여야 합니다.")
    return url


def resolve_url(base_url, url):
    """Make a server URL absolute; paths may or may not already include the app prefix."""
    if not url or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", url) or url.startswith("//"):
        if not is_safe_url(url):
            raise StudioError(f"허용되지 않는 URL입니다: {url!r}")
        absolute = url
    else:
        parts = urlsplit(base_url)
        path = url if url.startswith("/") else "/" + url
        prefix = parts.path.rstrip("/")
        has_prefix = bool(prefix) and re.match(re.escape(prefix) + r"(?:[/?#]|$)", path)
        absolute = f"{parts.scheme}://{parts.netloc}" + (path if has_prefix else prefix + path)
    return quote(absolute, safe="%/:?#[]@!$&'()*+,;=~")


def glb_filename(name):
    """A file name the server accepts: [A-Za-z0-9._-]+.glb."""
    stem = re.sub(r"\.glb$", "", re.split(r"[\\/]", name or "")[-1], flags=re.IGNORECASE)
    return (re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-") or "model") + ".glb"


def encode_multipart(fields, file_name, data):
    """Build a multipart/form-data body with one GLB; returns (body, Content-Type)."""
    parts = []
    for key, value in fields.items():
        if value is None:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise ValueError(f"invalid form field name: {key!r}")
        text = ("true" if value else "false") if isinstance(value, bool) else str(value)
        parts.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode() + text.encode())
    parts.append(
        f'Content-Disposition: form-data; name="file"; filename="{glb_filename(file_name)}"\r\n'
        "Content-Type: model/gltf-binary\r\n\r\n".encode() + data)
    return _multipart_body(parts)


def _multipart_body(parts):
    while True:
        boundary = f"----sffwiki-{uuid.uuid4().hex}"
        if not any(boundary.encode() in part for part in parts):
            break
    delimiter = f"--{boundary}\r\n".encode()
    body = b"".join(delimiter + part + b"\r\n" for part in parts) + f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def submission_fields(category, wiki_title, *, draft=True, part_id="", note="", license_id="CC-BY-4.0"):
    if not wiki_title.strip():
        raise StudioError("위키 문서 제목을 입력하세요.")
    return {
        "category": category,
        "wikiTitle": wiki_title.strip(),
        "draft": draft,
        "partId": part_id.strip() or None,
        "note": note.strip() or None,
        "license": license_id,
    }


def export_options(filepath, selection_only):
    """glTF exporter arguments required by Mechanical Datum Contract v2."""
    return {
        "filepath": filepath,
        "export_format": "GLB",
        "export_yup": True,
        "export_extras": True,
        "export_apply": True,
        "export_lights": False,
        "export_cameras": False,
        "use_selection": selection_only,
        "use_active_scene": True,  # the exporter would otherwise include every scene in the file
    }


def _check_text(check):
    return f"{check.get('label')}: {check.get('detail')}"


def format_validation(result):
    """Summarize a /validate response as (verdict, eligible, lines); passing checks are only counted."""
    validation = result.get("validation") or {}
    metrics = validation.get("metrics") or {}
    checks = validation.get("checks") or []
    lines = []
    if metrics.get("dimensionsMm"):
        lines.append("치수: " + " × ".join(f"{value:g}" for value in metrics["dimensionsMm"]) + " mm")
    if result.get("wikiExists") is False:
        lines.append(f"위키 문서 없음: {result.get('wikiTitle')}")
    lines += [f"[{check['severity'].upper()}] {_check_text(check)}"
              for check in sorted(checks, key=lambda check: check.get("severity") != "fail")
              if check.get("severity") in ("fail", "warn")]
    passed = sum(check.get("severity") == "pass" for check in checks)
    lines.append(f"통과 {passed}개 / 전체 {len(checks)}개")
    return str(result.get("verdict") or "fail"), result.get("eligible") is True, lines


def renamed_nodes(names, required):
    """Required nodes Blender renamed ("mate_primary.001") because the scene already had that name."""
    def is_required(name):
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in required)  # "socket_mobo_*" is a family
    return sorted(name for name in names if (base := re.sub(r"\.\d{3,}$", "", name)) != name and is_required(base))


def _json_object(body):
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def http_error_message(status, body, token=""):
    """Extract (message, code) from a FastAPI error body."""
    detail = (_json_object(body) or {}).get("detail")
    code = None
    message = ""
    if isinstance(detail, dict):
        code = detail.get("code")
        message = str(detail.get("message") or "")
        validation = detail.get("validation")
        if isinstance(validation, dict):
            failed = [_check_text(check) for check in validation.get("checks") or []
                      if check.get("severity") == "fail"]
            message = " / ".join([message or "GLB 검증을 통과하지 못했습니다.", *failed])
    elif isinstance(detail, list):
        message = "; ".join(str(item.get("msg", "")) for item in detail if isinstance(item, dict))
    elif isinstance(detail, str):
        message = detail
    message = message or "서버가 요청을 처리하지 못했습니다."
    label = f"HTTP {status}" + (f" {code}" if code else "")
    return redact(f"{message} ({label})", token), code


class _SafeRedirects(HTTPRedirectHandler):
    """Follow redirects for downloads only: urllib would silently turn a redirected POST into a GET."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        downgrade = req.full_url.startswith("https:") and not newurl.startswith("https:")
        if req.get_method() != "GET" or downgrade:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class StudioClient:
    def __init__(self, base_url, token="", timeout=TIMEOUT_SEC):
        self.base_url = normalize_base_url(base_url)
        self.timeout = timeout
        self._token = (token or "").strip()
        # Checked here because http.client would quote the whole header value in its own error.
        if self._token and not re.fullmatch(r"[\x21-\x7e]+", self._token):
            raise StudioError("API 토큰 형식이 올바르지 않습니다 (공백이나 제어 문자 포함).")
        parts = urlsplit(self.base_url)
        if self._token and parts.scheme == "http" and parts.hostname not in _LOOPBACK_HOSTS:
            raise StudioError("암호화되지 않은 http:// 주소로는 토큰을 보내지 않습니다. https://를 사용하세요.")
        self._opener = build_opener(_SafeRedirects)

    def _open(self, request):
        request.add_header("User-Agent", "sffwiki-studio-blender/" + ".".join(map(str, bl_info["version"])))
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.read()
        except HTTPError as exc:
            with exc:
                try:
                    body = exc.read()
                except (OSError, HTTPException):
                    body = b""
            message, code = http_error_message(exc.code, body, self._token)
            if exc.code == 413:
                message += " 파일이 업로드 용량 제한을 넘었습니다. 텍스처와 폴리곤을 줄이세요."
            raise StudioError(message, exc.code, code) from None
        except (URLError, OSError, HTTPException) as exc:
            large_upload = len(request.data or b"") > 1 << 20
            hint = " (파일이 업로드 용량 제한을 넘으면 서버가 연결을 끊을 수 있습니다)" if large_upload else ""
            raise StudioError(f"서버에 연결하지 못했습니다: {getattr(exc, 'reason', None) or exc}{hint}") from None

    def _json(self, path, data=None, content_type=None):
        request = Request(f"{self.base_url}/api/studio{path}", data=data, headers={"Accept": "application/json"})
        if content_type:
            request.add_header("Content-Type", content_type)
        if self._token:
            # Unredirected: urllib must not forward the token to another host.
            request.add_unredirected_header("Authorization", f"Bearer {self._token}")
        try:
            result = _json_object(self._open(request))
        except ValueError:
            result = None
        if result is None:
            raise StudioError("서버 응답이 올바른 JSON이 아닙니다. Studio URL을 확인하세요.")
        return result

    def get_model(self, part_id):
        return self._json(f"/models/{quote(part_id, safe='')}")

    def download_glb(self, url):
        """Fetch a published model. These are public, so the token is never sent."""
        data = self._open(Request(resolve_url(self.base_url, url)))
        if data[:4] != b"glTF":
            raise StudioError("서버가 보낸 파일이 GLB가 아닙니다.")
        return data

    def _upload(self, path, file_name, data, fields):
        return self._json(path, *encode_multipart(fields, file_name, data))

    def validate(self, file_name, data, category, wiki_title=""):
        fields = {"category": category, "wikiTitle": wiki_title.strip() or None}
        return self._upload("/validate", file_name, data, fields)

    def submit(self, file_name, data, fields):
        return self._upload("/submissions", file_name, data, fields)


# --- Blender UI --------------------------------------------------------------------------------

if bpy is not None:
    ADDON_ID = __package__ or __name__

    def _preferences(context):
        return context.preferences.addons[ADDON_ID].preferences

    def _token(context):
        return (_preferences(context).api_token or os.environ.get("SFFWIKI_TOKEN", "")).strip()

    def _client(context):
        if not getattr(bpy.app, "online_access", True):  # Blender 4.2+
            raise StudioError("환경설정 > 시스템 > 네트워크에서 온라인 액세스를 허용하세요.")
        return StudioClient(_preferences(context).base_url, _token(context))

    def _object_mode():
        # Edit-mode changes are not in the mesh yet, and importing needs object mode.
        if bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode="OBJECT")

    def _export_glb(context):
        """Export the scene; returns (file name, GLB bytes)."""
        props = context.scene.sffwiki_studio
        if props.selection_only and not context.selected_objects:
            raise StudioError("선택한 오브젝트가 없습니다. mate_primary와 소켓 Empty도 함께 선택하세요.")
        _object_mode()
        with tempfile.TemporaryDirectory(prefix="sffwiki-") as folder:
            path = Path(folder, "model.glb")
            bpy.ops.export_scene.gltf(**export_options(str(path), props.selection_only))
            if not path.is_file():
                raise StudioError("GLB를 내보내지 못했습니다.")
            return glb_filename(props.part_id or props.wiki_title), path.read_bytes()

    class SFFWikiPreferences(bpy.types.AddonPreferences):
        bl_idname = ADDON_ID

        base_url: bpy.props.StringProperty(name="Studio URL", default=DEFAULT_URL)
        api_token: bpy.props.StringProperty(
            name="API 토큰", subtype="PASSWORD",
            description="비워 두면 환경 변수 SFFWIKI_TOKEN을 사용. 입력한 값은 Blender 환경설정 파일에 평문으로 저장됨")

        def draw(self, context):
            self.layout.prop(self, "base_url")
            self.layout.prop(self, "api_token")

    class SFFWikiSceneProperties(bpy.types.PropertyGroup):
        # Saved in the .blend file, so the token must never be stored here.
        category: bpy.props.EnumProperty(name="카테고리", items=CATEGORIES, default="case")
        wiki_title: bpy.props.StringProperty(name="위키 문서", maxlen=160)
        part_id: bpy.props.StringProperty(name="부품 ID", maxlen=160)
        license: bpy.props.EnumProperty(name="라이선스", items=LICENSES, default="CC-BY-4.0")
        note: bpy.props.StringProperty(name="메모", maxlen=2000)
        draft: bpy.props.BoolProperty(
            name="초안으로 업로드", default=True, description="게시하지 않고 비공개로 올려 3D 프리뷰에서 먼저 확인")
        selection_only: bpy.props.BoolProperty(
            name="선택한 것만 내보내기", default=False, description="mate_primary와 소켓 Empty도 함께 선택해야 함")
        verdict: bpy.props.StringProperty()
        eligible: bpy.props.BoolProperty()
        check_summary: bpy.props.StringProperty()
        submission_id: bpy.props.StringProperty()
        submission_status: bpy.props.StringProperty()
        preview_url: bpy.props.StringProperty()

    class _StudioOperator:
        """Runs ``run`` with a wait cursor and reports failures in the status bar."""

        def execute(self, context):
            context.window_manager.progress_begin(0, 1)
            try:
                self.run(context, context.scene.sffwiki_studio)
            except (StudioError, RuntimeError, OSError) as exc:  # bpy operators raise RuntimeError
                self.report({"ERROR"}, redact(str(exc), _token(context)))
                return {"CANCELLED"}
            finally:
                context.window_manager.progress_end()
            return {"FINISHED"}

    class SFFWIKI_OT_pull_model(_StudioOperator, bpy.types.Operator):
        bl_idname = "sffwiki.pull_model"
        bl_label = "모델 가져오기"
        bl_description = "부품 ID로 게시된 모델을 내려받아 현재 씬에 추가"
        bl_options = {"REGISTER", "UNDO"}

        def run(self, context, props):
            part_id = props.part_id.strip()
            if not part_id:
                raise StudioError("부품 ID를 입력하세요.")
            client = _client(context)
            model = client.get_model(part_id)
            if not model.get("glbUrl"):
                raise StudioError("이 부품에는 아직 3D 모델이 없습니다.")
            data = client.download_glb(model["glbUrl"])
            _object_mode()
            before = set(bpy.data.objects)
            with tempfile.TemporaryDirectory(prefix="sffwiki-") as folder:
                path = Path(folder, glb_filename(part_id))
                path.write_bytes(data)
                try:
                    bpy.ops.import_scene.gltf(filepath=str(path))
                except RuntimeError as exc:
                    if "EXT_meshopt_compression" in str(exc):
                        raise StudioError("이 Blender 버전은 Meshopt 압축 모델을 읽지 못합니다. "
                                          "최신 Blender로 업데이트하세요.") from None
                    raise
            props.wiki_title = model.get("wikiTitle") or ""
            if model.get("category") in {item[0] for item in CATEGORIES}:
                props.category = model["category"]
            renamed = renamed_nodes(
                [obj.name for obj in set(bpy.data.objects) - before], model.get("requiredNodes") or [])
            if renamed:
                self.report({"WARNING"}, "씬에 같은 이름이 있어 필수 노드 이름이 바뀌었습니다: " + ", ".join(renamed))
            else:
                self.report({"INFO"}, f"가져오기 완료: {model.get('name')}")

    class SFFWIKI_OT_validate_scene(_StudioOperator, bpy.types.Operator):
        bl_idname = "sffwiki.validate_scene"
        bl_label = "검수"
        bl_description = "씬을 GLB로 내보내 서버에서 검수 (저장하지 않음)"

        def run(self, context, props):
            props.verdict = props.check_summary = ""
            props.eligible = False
            client = _client(context)
            result = client.validate(*_export_glb(context), props.category, props.wiki_title)
            props.verdict, props.eligible, lines = format_validation(result)
            props.check_summary = "\n".join(lines)
            self.report({"INFO"} if props.eligible else {"WARNING"}, f"검수 결과: {props.verdict.upper()}")

    class SFFWIKI_OT_upload_model(_StudioOperator, bpy.types.Operator):
        bl_idname = "sffwiki.upload_model"
        bl_label = "업로드"
        bl_description = "씬을 GLB로 내보내 Build Studio에 제출"

        def invoke(self, context, event):
            if context.scene.sffwiki_studio.draft:
                return self.execute(context)
            return context.window_manager.invoke_confirm(self, event)  # this one publishes

        def run(self, context, props):
            fields = submission_fields(
                props.category, props.wiki_title, draft=props.draft, part_id=props.part_id,
                note=props.note, license_id=props.license)
            props.submission_id = props.submission_status = props.preview_url = ""
            client = _client(context)
            record = client.submit(*_export_glb(context), fields)
            props.submission_id = record.get("id") or ""
            props.submission_status = record.get("status") or ""
            if record.get("previewUrl"):
                props.preview_url = resolve_url(client.base_url, record["previewUrl"])
            self.report({"INFO"}, f"업로드 완료: {props.submission_id} ({props.submission_status})")

    class SFFWIKI_OT_open_preview(bpy.types.Operator):
        bl_idname = "sffwiki.open_preview"
        bl_label = "3D 프리뷰 열기"
        bl_description = "업로드한 모델을 브라우저의 Build Studio에서 확인"

        @classmethod
        def poll(cls, context):
            return bool(context.scene.sffwiki_studio.preview_url)

        def execute(self, context):
            url = context.scene.sffwiki_studio.preview_url
            if not is_safe_url(url):
                self.report({"ERROR"}, "http(s) 주소가 아니어서 열지 않았습니다.")
                return {"CANCELLED"}
            webbrowser.open(url)
            return {"FINISHED"}

    class SFFWIKI_PT_studio(bpy.types.Panel):
        bl_idname = "SFFWIKI_PT_studio"
        bl_label = "SFFWiki Studio"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "SFFWiki Studio"

        def draw(self, context):
            layout = self.layout
            prefs = _preferences(context)
            props = context.scene.sffwiki_studio

            box = layout.box()
            box.prop(prefs, "base_url")
            box.prop(prefs, "api_token")
            if not prefs.api_token:
                found = bool(os.environ.get("SFFWIKI_TOKEN"))
                box.label(text="SFFWIKI_TOKEN 사용 중" if found else "API 토큰이 필요합니다",
                          icon="CHECKMARK" if found else "INFO")

            col = layout.column()
            col.prop(props, "part_id")
            col.operator("sffwiki.pull_model", icon="IMPORT")
            col.separator()
            for name in ("category", "wiki_title", "license", "note", "selection_only"):
                col.prop(props, name)

            layout.operator("sffwiki.validate_scene", icon="VIEWZOOM")
            if props.verdict:
                box = layout.box()
                box.label(text=f"{props.verdict.upper()} / {'제출 가능' if props.eligible else '제출 불가'}",
                          icon="CHECKMARK" if props.eligible else "ERROR")
                for line in props.check_summary.splitlines():
                    box.label(text=line)

            layout.prop(props, "draft")
            layout.operator("sffwiki.upload_model", text="초안 업로드" if props.draft else "업로드 및 게시",
                            icon="EXPORT")
            if props.submission_id:
                box = layout.box()
                box.label(text=f"{props.submission_id} ({props.submission_status})")
                box.operator("sffwiki.open_preview", icon="URL")

    CLASSES = (
        SFFWikiPreferences,
        SFFWikiSceneProperties,
        SFFWIKI_OT_pull_model,
        SFFWIKI_OT_validate_scene,
        SFFWIKI_OT_upload_model,
        SFFWIKI_OT_open_preview,
        SFFWIKI_PT_studio,
    )

    def register():
        for cls in CLASSES:
            bpy.utils.register_class(cls)
        bpy.types.Scene.sffwiki_studio = bpy.props.PointerProperty(type=SFFWikiSceneProperties)

    def unregister():
        del bpy.types.Scene.sffwiki_studio
        for cls in reversed(CLASSES):
            bpy.utils.unregister_class(cls)

    if __name__ == "__main__":
        register()
