"""Build Studio MCP tools: look up, generate and register 3D models, and open upload sessions."""

import base64
import ipaddress
import json
import os
import re
import shlex
import threading
from http.cookiejar import DefaultCookiePolicy
from io import BytesIO
from typing import Literal, Required
from urllib.parse import quote, urlsplit

import requests
from mcp.types import ImageContent, TextContent
from PIL import Image, ImageOps
from typing_extensions import TypedDict
from urllib3.exceptions import NewConnectionError

from app.core.async_io import run_sync
from app.images.files import download_chatgpt_image
from app.integrations.http import FetchError, fetch
from app.integrations.mediawiki import MediaWikiError, WikiApi, WikiApiError
from app.mcp_server import context
from app.wikitext.image_check import MAX_PIXELS

_API_PATH = "/api/studio"
_PUBLIC_API_URL = "https://sffwiki.org/build-studio/api/studio"
_PRIVATE_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home.arpa")
# (connect, read) seconds. A render waits up to 45 s in Studio. Registering may optimize, preview and
# upload the model, so it gets the same 120 s the reverse proxy allows for it.
_TIMEOUT = (5, 60)
_REGISTER_TIMEOUT = (5, 120)
Category = Literal[
    "case", "mobo", "gpu", "cooler", "aio", "aio_rad", "ram", "psu", "fan_top", "fan_rear"
]


def _api_url():
    return os.getenv("STUDIO_API_URL") or _PUBLIC_API_URL


def _is_public_address(url):
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return False
    if parts.scheme != "https" or "@" in parts.netloc:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith(_PRIVATE_SUFFIXES)


def _public_root():
    """The Build Studio address users can reach.

    STUDIO_PUBLIC_API_URL always wins. Without it STUDIO_API_URL is shown only if it looks public;
    an internal address is never shown, the official one is used instead.
    """
    url = os.getenv("STUDIO_PUBLIC_API_URL")
    if not url:
        url = _api_url() if _is_public_address(_api_url()) else _PUBLIC_API_URL
    return url.rstrip("/").removesuffix(_API_PATH)


def _public_url(url):
    return _public_root() + url if url and url.startswith("/") else url


def _public_urls(payload, *keys):
    return {key: _public_url(payload.get(key)) for key in keys}


def _post(path, headers, **kwargs):
    return request(path, "POST", headers=headers, **kwargs)


_local = threading.local()


def _http_session():
    """This thread's connection pool. It keeps connections only, never anything about a caller.

    Credentials go with each request. Cookies are neither stored nor sent, .netrc and proxy settings
    are ignored, and nothing is retried because a repeated POST could register a model twice.
    """
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        session.trust_env = False
        session.verify = True
        session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        adapter = requests.adapters.HTTPAdapter(max_retries=0)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _local.session = session
    return session


def _never_sent(exc):
    """Whether the request certainly did not reach Studio."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    reason = getattr(exc.args[0], "reason", None) if exc.args else None
    return isinstance(reason, NewConnectionError)


def _outcome_unknown(**extra):
    return {
        "error": "studio_outcome_unknown",
        **extra,
        "message": "Studio가 요청을 처리했는지 확인하지 못했고, 자동으로 다시 보내지 않았습니다. 등록이나 게시 요청이었다면 get_3d_model_info로 확인한 뒤에만 다시 시도하세요.",
    }


def request(path, method="GET", timeout=_TIMEOUT, **kwargs):
    url = _api_url().rstrip("/") + path
    try:
        response = _http_session().request(
            method, url, timeout=timeout, allow_redirects=False, **kwargs
        )
    except requests.RequestException as exc:
        if method == "GET" or _never_sent(exc):
            return {"error": "studio_unavailable"}
        return _outcome_unknown()
    try:
        result = response.json()
    except ValueError:
        result = None
    if not isinstance(result, dict):
        if method != "GET" and response.status_code in (502, 504):  # the proxy gave up waiting
            return _outcome_unknown(status=response.status_code)
        return {"error": "studio_invalid_response", "status": response.status_code}
    if not 200 <= response.status_code < 300:
        error = {
            "error": "studio_request_failed",
            "status": response.status_code,
            "detail": result.get("detail", ""),
        }
        retry_after = response.headers.get("Retry-After", "")
        if retry_after.isdecimal():
            error["retry_after_seconds"] = int(retry_after)
        return error
    return result


DRAFT_SUMMARY = "Build Studio 3D 모델 업로드 시 문서 자동 생성"
_JOB_ID = re.compile(r"[A-Za-z0-9_-]{8,24}")


def _draft_text(title):
    """Minimal placeholder article; never invent specifications."""
    return (
        f"'''{title}'''은(는) SFFWiki 3D Build Studio에 3D 모델이 등록된 제품 문서입니다.\n\n"
        "== 개요 ==\n"
        "<!-- 제품 사양과 설명을 채워 주세요. -->\n"
    )


_BLOCKED = {
    "user",
    "user talk",
    "talk",
    "file",
    "file talk",
    "image",
    "image talk",
    "template",
    "template talk",
    "category",
    "category talk",
    "special",
    "mediawiki",
    "mediawiki talk",
    "help",
    "help talk",
    "module",
    "module talk",
    "project",
    "project talk",
    "media",
    "sffwiki",
    "sffwiki talk",
    "timedtext",
    "timedtext talk",
    "widget",
    "widget talk",
    "form",
    "form talk",
    "사용자",
    "사용자토론",
    "사용자 토론",
    "토론",
    "파일",
    "파일토론",
    "파일 토론",
    "그림",
    "그림토론",
    "그림 토론",
    "틀",
    "틀토론",
    "틀 토론",
    "분류",
    "분류토론",
    "분류 토론",
    "특수",
    "특수기능",
    "미디어위키",
    "미디어위키토론",
    "미디어위키 토론",
    "도움말",
    "도움말토론",
    "도움말 토론",
    "모듈",
    "모듈토론",
    "모듈 토론",
    "프로젝트",
    "프로젝트토론",
    "프로젝트 토론",
    "미디어",
    "위키",
    "양식",
    "양식토론",
    "양식 토론",
}


# The product-title rules of Studio (prototypes/build-studio/backend/app/domain/wiki_titles.py).
_ILLEGAL_TITLE = re.compile(r"[\x00-\x1f\x7f-\x9f#\[\]{}<>|]")
_MAIN_PAGES = {"대문", "main page"}
_REVIEWS = "후기"


def _invalid_title(title):
    """True unless the title can name a product document: no other namespace, main page or review."""
    if not isinstance(title, str) or _ILLEGAL_TITLE.search(title):
        return True
    normalized = " ".join(title.replace("_", " ").split())
    prefix, sep, _ = normalized.partition(":")
    if not normalized or (sep and (not prefix or prefix.strip().casefold() in _BLOCKED)):
        return True
    parts = [part.strip() for part in normalized.split("/")]
    return "/".join(parts).casefold() in _MAIN_PAGES or _REVIEWS in parts


def _is_pending(session):
    return "pending" in (session.groups or [])


def _on_behalf(session):
    # Header values must be latin-1; wiki usernames may be Korean, so percent-encode.
    return {"X-Studio-On-Behalf-Of": quote(session.username or "", safe="")}


def _studio_headers(session):
    """Admins with STUDIO_ADMIN_TOKEN use it; every other approved member uses the
    internal service token. Both name the wiki account in X-Studio-On-Behalf-Of."""
    admin_token = os.getenv("STUDIO_ADMIN_TOKEN")
    if session.is_admin and admin_token:
        return {"X-Studio-Admin-Token": admin_token, **_on_behalf(session)}, None
    return _service_headers(session)


def _service_headers(session):
    token = os.getenv("STUDIO_SERVICE_TOKEN")
    if not token:
        return None, {"error": "studio_service_unconfigured"}
    return {"X-Studio-Service-Token": token, **_on_behalf(session)}, None


_APPROVAL_PENDING = {
    "error": "approval_pending",
    "message": "SFFWiki 가입 승인 대기(pending) 계정은 Build Studio 웹 업로드(/build-studio/?mode=submit)로 검수 제출하세요.",
}


def _approved_headers(session):
    """Approved members may publish immediately; pending accounts use the Build Studio web upload."""
    if _is_pending(session):
        return None, dict(_APPROVAL_PENDING)
    return _studio_headers(session)


def _publish_page(publish, page_title, category, headers):
    return _verify_page(page_title, category, headers) if publish else {}


def _verify_page(page_title, category, headers):
    page = request(
        "/wiki/verify", params={"title": page_title, "category": category}, headers=headers
    )
    if (
        page.get("error")
        or page.get("source") != "mediawiki"
        or type(page.get("exists")) is not bool
        or "확인할 수 없습니다" in (page.get("reason") or "")
    ):
        return {"error": "wiki_unavailable"}
    if _invalid_title(page.get("wikiTitle") or page_title):
        return {"error": "invalid_page_title"}
    return page


def _ensure_wiki_page(session, title):
    if _invalid_title(title):
        return {"error": "invalid_page_title"}
    try:
        api = WikiApi(cookies=session.wiki_cookies)
        response = api.post(
            action="edit",
            title=title,
            text=_draft_text(title),
            summary=DRAFT_SUMMARY,
            createonly=1,
            token=api.token("csrf"),
        )
        edit = response.get("edit")
        if not isinstance(edit, dict) or edit.get("result") != "Success":
            return {"error": "wiki_page_create_failed"}
    except WikiApiError as exc:
        if getattr(exc, "code", None) == "articleexists":
            return None
        return {"error": "wiki_page_create_failed", "detail": str(exc)}
    except MediaWikiError as exc:
        return {"error": "wiki_page_create_failed", "detail": str(exc)}
    return None


def _case_design_error(shapes):
    groups = {}
    axes = {
        "shell": (1, 1),
        "left": (0, -1),
        "right": (0, 1),
        "front": (2, 1),
        "rear": (2, -1),
        "top": (1, 1),
        "bottom": (1, -1),
    }
    gpu_interfaces = {"pcie.x16.v1", "gpu.pcie.v1", "gpu.vertical.v1"}
    gpu_markers = 0
    for shape in shapes:
        if shape.get("operation") == "subtract":
            continue
        if shape["kind"] == "marker":
            name = shape.get("name", "")
            if isinstance(name, str) and name.startswith("socket_gpu_"):
                e = shape.get("extras", {})
                if not isinstance(e, dict) or e.get("mountInterface") not in gpu_interfaces:
                    return f"{name}: require extras.mountInterface in {sorted(gpu_interfaces)}"
                gpu_markers += 1
            continue
        e = shape.get("extras", {})
        part, role, t = e.get("part"), e.get("panelRole"), e.get("travel")
        name = shape["name"]
        if (
            type(part) is not int
            or not 0 < part <= 9007199254740991
            or not isinstance(role, str)
            or not isinstance(e.get("label"), str)
            or not e["label"].strip()
            or e.get("travelSpace") != "gltf"
            or not isinstance(t, list)
            or len(t) != 3
            or any(type(x) not in (int, float) or not abs(x) <= 5000 for x in t)
        ):
            return f"{name}: require part, label, panelRole, travelSpace=gltf, travel[3] mm"
        if groups.setdefault(part, (role, t)) != (role, t):
            return f"{name}: inconsistent role or travel for part {part}"
        if role in axes:
            axis, sign = axes[role]
            if t[axis] * sign <= 1 or any(x for i, x in enumerate(t) if i != axis):
                return f"{name}: use outward travel >1 mm on the {role} axis only"
        elif role != "internal" and (role != "fixed" or any(t)):
            return f"{name}: invalid panelRole or fixed travel"
    roles = {part: role for part, (role, _) in groups.items()}
    if "shell" in roles.values():
        if (
            roles.get(4) != "shell"
            or roles.get(5) != "rear"
            or {"left", "right"}.intersection(roles.values())
        ):
            return "Lift-off enclosure requires shell part 4 and rear part 5 instead of side panels"
    elif not {"left", "right"}.issubset(roles.values()):
        return "Separate left (-X) and right (+X) panel groups are required"
    if gpu_markers < 1:
        return "At least one GPU mount marker (socket_gpu_*, mountInterface=pcie.x16.v1) with slot position and orientation is required"


_RENDER_QUEUED = "렌더링이 아직 끝나지 않아 등록하지 않았습니다. 같은 설계를 다시 생성하지 말고 job_id를 보관하세요."
_REVIEW_QUEUED = "바로 게시되지 않고 검수 대기열에 들어갔습니다. 관리자가 승인하면 공개됩니다."


def _render(
    session,
    page_title,
    category,
    shapes,
    publish,
    mount_interface=None,
    chassis_layout=None,
    finishes=None,
    fixed_parts=None,
):
    if _invalid_title(page_title):
        return {"error": "invalid_page_title"}
    headers, err = _approved_headers(session)
    if err:
        return err
    page = _publish_page(publish, page_title, category, headers)
    if page.get("error"):
        return page
    if category == "case" and (issue := _case_design_error(shapes)):
        return {"error": "invalid_case_motion", "detail": issue}
    payload = {
        "title": page_title,
        "category": category,
        "shapes": shapes,
        "publish": False,
        "wait": True,
    }
    if mount_interface:
        payload["mount_interface"] = mount_interface
    if chassis_layout:
        payload["chassis_layout"] = chassis_layout
    if finishes is not None:
        payload["finishes"] = finishes
    if fixed_parts is not None:
        payload["fixed_parts"] = fixed_parts
    rendered = _post("/render", headers, json=payload)
    if rendered.get("status") == "queued":
        # Accepted but not finished: nothing to inspect or register yet.
        rendered["message"] = _RENDER_QUEUED
    if publish and rendered.get("status") == "ready":
        if not (rendered.get("validation") or {}).get("eligible"):
            rendered["publish_blocked"] = True
        else:
            submission = _register(
                session, page_title, category, None, None, rendered.get("job_id"), True
            )
            # The render itself succeeded, so its job_id and sheet stay usable either way.
            key = "submission_error" if submission.get("error") else "submission"
            rendered[key] = submission
    return rendered


def _submit(session, page_title, category, headers, publish, path, **kwargs):
    page = _publish_page(publish, page_title, category, headers)
    if page.get("error"):
        return page
    result = _post(path, headers, timeout=_REGISTER_TIMEOUT, **kwargs)
    # Only this response proves Studio checked ownership, GLB and submission type before edit.
    detail = result.get("detail")
    if (
        publish
        and not page["exists"]
        and result.get("status") == 422
        and isinstance(detail, dict)
        and detail.get("code") == "wiki_page_required"
    ):
        error = _ensure_wiki_page(session, page.get("wikiTitle") or page_title)
        if error:
            return error
        page = _verify_page(page_title, category, headers)
        if page.get("error"):
            return page
        if not page["exists"]:
            return {"error": "wiki_unavailable"}
        result = _post(path, headers, timeout=_REGISTER_TIMEOUT, **kwargs)
    result.pop("previewThumbnail", None)
    if publish and result.get("status") == "pending":
        # Studio accepts but does not publish some updates, such as another member's model.
        result.update(published=False, message=_REVIEW_QUEUED)
    return result


# Studio's limits for previewThumbnail: WebP up to this many bytes, JPEG up to this many characters
# for the whole data URI, nothing else.
_MAX_WEBP_BYTES = 262_144
_MAX_JPEG_URI_CHARS = 36_000
_PREVIEW_ATTEMPTS = ((1280, 85), (1280, 70), (1024, 70), (768, 65), (512, 60), (320, 50))


def _preview_webp(content):
    """Re-encode an image as an upright WebP that Studio accepts, or raise ValueError."""
    try:
        with Image.open(BytesIO(content)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("preview has too many pixels")
            # Lets the JPEG decoder skip detail that the resize would drop anyway.
            image.draft("RGB", (_PREVIEW_ATTEMPTS[0][0],) * 2)
            upright = ImageOps.exif_transpose(image)
        if upright.mode.startswith("I"):  # 16-bit grey would be clipped to white
            upright = upright.point(lambda value: value / 256).convert("L")
        upright = upright.convert("RGBA" if upright.has_transparency_data else "RGB")
        for edge, quality in _PREVIEW_ATTEMPTS:
            upright.thumbnail((edge, edge))
            output = BytesIO()
            upright.save(output, "WEBP", quality=quality, icc_profile=b"")
            if output.tell() <= _MAX_WEBP_BYTES:
                return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("preview cannot be decoded") from exc
    raise ValueError("preview is too large")


def _preview_uri(image):
    """The data URI for a checked image; only converts what Studio would refuse as it is."""
    uri = f"data:{image['mime']};base64,{image['base64']}"
    if image["mime"] == "image/jpeg" and len(uri) <= _MAX_JPEG_URI_CHARS:
        return uri
    content = base64.b64decode(image["base64"])
    if image["mime"] == "image/webp" and len(content) <= _MAX_WEBP_BYTES:
        return uri
    return "data:image/webp;base64," + base64.b64encode(_preview_webp(content)).decode()


def _register(
    session,
    page_title,
    category,
    model,
    preview,
    job_id,
    publish,
    submission_type=None,
    license="CC-BY-4.0",
):
    if not model and not job_id:
        return {"error": "model_or_job_id_required"}
    if submission_type not in (None, "new", "update"):
        return {"error": "invalid_submission_type"}
    if job_id and not _JOB_ID.fullmatch(job_id):
        return {"error": "invalid_job_id"}
    if _invalid_title(page_title):
        return {"error": "invalid_page_title"}
    headers, err = _approved_headers(session)
    if err:
        return err
    if job_id:
        body = {
            "page_title": page_title,
            "category": category,
            "publish": publish,
            "license": license,
        }
        if submission_type:
            body["submission_type"] = submission_type
        return _submit(
            session, page_title, category, headers, publish, f"/render/{job_id}/register", json=body
        )

    try:
        glb = fetch(model.download_url, timeout=25, max_bytes=50 * 1024 * 1024)
        if (
            glb.status != 200
            or len(glb.content) < 12
            or glb.content[:8] != b"glTF\x02\x00\x00\x00"
            or int.from_bytes(glb.content[8:12], "little") != len(glb.content)
        ):
            return {"error": "invalid_glb"}
        fields = {
            "wikiTitle": page_title,
            "category": category,
            "author": session.username,
            "autoApprove": str(publish).lower(),
            "sourceChannel": "gpt_plugin",
            "license": license,
        }
        if submission_type:
            fields["submissionType"] = submission_type
        if preview:
            fields["previewThumbnail"] = _preview_uri(download_chatgpt_image(preview.model_dump()))
    except (FetchError, ValueError):
        return {"error": "attachment_invalid_or_unavailable"}

    return _submit(
        session,
        page_title,
        category,
        headers,
        publish,
        "/submissions",
        data=fields,
        files={"file": ("model.glb", glb.content, "model/gltf-binary")},
    )


_RECENT_REVISIONS = 5
_RULE_FIELDS = (
    "label",
    "originSummary",
    "orientationSummary",
    "originCheck",
    "mountInterface",
    "mountInterfaces",
    "requiredNodes",
    "optionalNodes",
    "budgets",
)
_AIO_CATEGORIES = ("aio", "aio_rad")
_REFERENCE_DIM_CATEGORIES = {"case", "mobo", "psu"}


def _spec_rules_for(rules, category):
    if not isinstance(rules, dict) or rules.get("error") or not category:
        return None
    rule = (rules.get("categories") or {}).get(category) or {}
    return {key: rule[key] for key in _RULE_FIELDS if key in rule} or None


def _modeling_rules_for(rules, category):
    if not isinstance(rules, dict) or rules.get("error") or not category:
        return None
    out = {}
    if isinstance(rules.get("coordinateSystem"), dict):
        out["coordinateSystem"] = rules["coordinateSystem"]
    modeling = rules.get("modelingRules")
    if isinstance(modeling, dict):
        if isinstance(modeling.get("coordinateNotes"), dict):
            out["coordinateNotes"] = modeling["coordinateNotes"]
        poses = modeling.get("standardSocketPoses")
        if isinstance(poses, dict) and category in poses:
            out["standardSocketPoses"] = poses[category]
        ref_dims = modeling.get("referenceDimensionsMm")
        if category in _REFERENCE_DIM_CATEGORIES and isinstance(ref_dims, dict):
            out["referenceDimensionsMm"] = ref_dims
        req_views = modeling.get("requiredReferenceViews")
        if isinstance(req_views, dict):
            rv = {}
            if isinstance(req_views.get("sufficiencyPolicy"), str):
                rv["sufficiencyPolicy"] = req_views["sufficiencyPolicy"]
            cat_views = (req_views.get("categories") or {}).get(category)
            if isinstance(cat_views, list):
                rv["views"] = cat_views
            if rv:
                out["requiredReferenceViews"] = rv
        craft = modeling.get("craftsmanshipRules")
        if isinstance(craft, dict):
            out["craftsmanshipRules"] = craft
        fit_check = modeling.get("visualFitCheck")
        if isinstance(fit_check, dict):
            applies_to = fit_check.get("appliesTo")
            if isinstance(applies_to, list) and category in applies_to:
                out["visualFitCheck"] = {
                    key: fit_check[key]
                    for key in ("purpose", "procedure", "canonicalReferenceParts")
                    if key in fit_check
                }
        fallback = modeling.get("noManualFallbackRules")
        if isinstance(fallback, dict):
            fb = {}
            if isinstance(fallback.get("evidenceHierarchy"), list):
                fb["evidenceHierarchy"] = fallback["evidenceHierarchy"]
            cat_rules = (fallback.get("categories") or {}).get(category)
            if isinstance(cat_rules, dict):
                fb["categoryRules"] = cat_rules
            if fb:
                out["noManualFallbackRules"] = fb
    relationships = rules.get("matingRelationships")
    if isinstance(relationships, list):
        matched = [
            rel
            for rel in relationships
            if isinstance(rel, dict)
            and (rel.get("parentCategory") == category or rel.get("childCategory") == category)
        ]
        if matched:
            out["matingRelationships"] = matched
    return out or None


def _recent_revisions(history):
    """Newest first; entries without a usable revision number are dropped."""
    revisions = history.get("revisions")
    if history.get("error") or not isinstance(revisions, list):
        return None
    usable = [r for r in revisions if isinstance(r, dict) and isinstance(r.get("revision"), int)]
    usable.sort(key=lambda r: r["revision"], reverse=True)
    return [
        {key: r.get(key) for key in ("revision", "active", "author", "createdAt", "note")}
        for r in usable[:_RECENT_REVISIONS]
    ]


def _radiator_only_asset(title):
    """An AIO with only its radiator published; /asset-by-page reports waterblocks."""
    page = request("/wiki/verify", params={"title": title, "category": "aio_rad"})
    found = page.get("hasExistingModel") is True and isinstance(page.get("matchedId"), str)
    error = {key: page[key] for key in ("error", "status", "detail") if key in page}
    return {**(error if "error" in error else {}), "found": found, "id": page.get("matchedId")}


def _radiator_info(detail):
    return {
        **_public_urls(detail, "radiatorGlbUrl"),
        "radiatorActiveRevision": detail.get("radiatorActiveRevision"),
        "radiatorRevisionCount": detail.get("radiatorRevisionCount"),
    }


def _model_info(title, category=None):
    if _invalid_title(title):
        return {"error": "invalid_page_title"}
    asset = request("/asset-by-page", params={"title": title})
    if asset.get("error"):
        return asset
    if not asset.get("found") and category in _AIO_CATEGORIES:
        asset = _radiator_only_asset(title)
        if asset.get("error"):
            return {key: value for key, value in asset.items() if key not in ("found", "id")}
    if not asset.get("found") or not asset.get("id"):
        if not category:
            return {"found": False, "title": title}
        rules = request("/spec-rules")
        return {
            "found": False,
            "title": title,
            "category": category,
            "specRules": _spec_rules_for(rules, category),
            "modelingRules": _modeling_rules_for(rules, category),
        }
    path = f"/models/{quote(asset['id'], safe='')}"
    detail = request(path)
    if detail.get("error"):
        return detail
    resolved_category = detail.get("category") or category
    is_aio = resolved_category == "aio"
    radiator = category == "aio_rad" and resolved_category in ("aio", "cooler")
    # The model itself is known by now; history and rules only add context.
    if radiator:
        history = request(path + "/revisions", params={"slot": "radiator"})
    else:
        history = request(path + "/revisions")
    rules = request("/spec-rules")
    if radiator:
        rule = _spec_rules_for(rules, "aio_rad") or {}
        # The catalog entry describes the waterblock; these belong to the requested radiator.
        detail = {
            **detail,
            "mountInterface": detail.get("radiatorMountInterface") or rule.get("mountInterface"),
            "requiredNodes": rule.get("requiredNodes"),
        }
        resolved_category = "aio_rad"
    # Cases always report both lists; parts only the ones they have.
    appearance = {
        key: detail.get(key) or []
        for key in ("finishes", "fixedParts")
        if resolved_category == "case" or detail.get(key)
    }
    return {
        "found": True,
        "title": title,
        "id": detail.get("id"),
        "name": detail.get("name"),
        "category": resolved_category,
        "wikiTitle": detail.get("wikiTitle"),
        "wikiUrl": detail.get("wikiUrl"),
        **_public_urls(detail, "glbUrl", "previewUrl"),
        "dimensionsMm": detail.get("dimensionsMm"),
        "mountInterface": detail.get("mountInterface"),
        "requiredNodes": detail.get("requiredNodes"),
        "source": detail.get("source"),
        "owner": detail.get("owner"),
        "activeRevision": detail.get("activeRevision"),
        "revisionCount": detail.get("revisionCount"),
        **(_radiator_info(detail) if is_aio or radiator else {}),
        **appearance,
        "recentRevisions": _recent_revisions(history),
        "specRules": _spec_rules_for(rules, resolved_category),
        "modelingRules": _modeling_rules_for(rules, resolved_category),
    }


def _same_title(first, second):
    return _title_words(first) == _title_words(second)


def _title_words(title):
    return " ".join(str(title or "").replace("_", " ").split()).casefold()


def _delete_model(session, title, slot, reason, part_id, dry_run):
    """Unlist a published model. Its files, revisions and wiki page are kept."""
    if _invalid_title(title):
        return {"error": "invalid_page_title"}
    headers, err = _approved_headers(session)
    if err:
        return err
    missing = {
        "error": "model_not_found",
        "page_title": title,
        "slot": slot,
        "message": "이 문서에는 삭제할 공개 3D 모델이 없습니다.",
    }
    named = bool(part_id)
    if not named:
        asset = request("/asset-by-page", params={"title": title})
        if not asset.get("error") and not asset.get("found"):
            asset = _radiator_only_asset(title)
        if asset.get("error"):
            return {key: value for key, value in asset.items() if key not in ("found", "id")}
        part_id = asset.get("id") if asset.get("found") else None
        if not part_id:
            return missing
    if part_id in {".", ".."} or "/" in part_id:
        return {"error": "invalid_part_id"}
    path = f"/models/{quote(part_id, safe='')}"
    detail = request(path)
    if detail.get("error"):
        return detail
    if named and not _same_title(detail.get("wikiTitle"), title):
        return {
            "error": "page_title_mismatch",
            "part_id": part_id,
            "wiki_title": detail.get("wikiTitle"),
            "message": "part_id의 모델이 이 문서의 모델이 아닙니다. 대상을 다시 확인하세요.",
        }
    models = {
        "primary": ("glbUrl", "activeRevision"),
        "radiator": ("radiatorGlbUrl", "radiatorActiveRevision"),
    }
    slots = [name for name in models if slot in ("all", name) and detail.get(models[name][0])]
    if not slots:
        return {**missing, "part_id": part_id}
    target = {
        "page_title": title,
        "part_id": part_id,
        "name": detail.get("name"),
        "wiki_title": detail.get("wikiTitle"),
        "slot": slot,
        "wiki_page_deleted": False,
    }
    if dry_run:
        return {
            "dry_run": True,
            "deleted": False,
            **target,
            "slots_to_remove": slots,
            "active_revisions": {name: detail.get(models[name][1]) for name in slots},
            "source": detail.get("source"),
            "owner": detail.get("owner"),
            "message": "미리보기입니다. 사용자가 이 모델의 삭제를 확인하면 dry_run=false로 다시 호출하세요. 소유자(또는 관리자)인지는 실행할 때 확인합니다.",
        }
    result = request(path, "DELETE", headers=headers, params={"slot": slot, "note": reason})
    if result.get("error"):
        return {"dry_run": False, "deleted": False, **target, **result}
    if result.get("partId") != part_id or not isinstance(result.get("removedSlots"), list):
        return {"dry_run": False, "deleted": None, **target, **_outcome_unknown()}
    unlisted = result.get("unlistedFromCatalog") is True
    return {
        "dry_run": False,
        "deleted": True,
        **target,
        "removed_slots": result["removedSlots"],
        "previous_revisions": result.get("previousRevisions"),
        "unlisted_from_catalog": unlisted,
        "message": "공개 카탈로그에서 모델을 내렸습니다. 위키 문서, 모델 파일, 버전 기록은 유지됩니다."
        if unlisted
        else "커뮤니티 모델을 내렸고, 원래의 공식 모델이 다시 제공됩니다.",
    }


def _set_case_finishes(session, title, finishes, fixed_parts, clear, part_id):
    """Set or clear custom/two-tone color finishes for a published case or part without re-uploading."""
    if _invalid_title(title):
        return {"error": "invalid_page_title"}
    headers, err = _approved_headers(session)
    if err:
        return err
    if not clear and not finishes:
        return {
            "error": "finishes_required",
            "message": "finishes 목록을 1개 이상 전달하거나 clear=true를 지정하세요.",
        }
    named = bool(part_id)
    if not named:
        asset = request("/asset-by-page", params={"title": title})
        if not asset.get("error") and not (asset.get("found") and asset.get("id")):
            asset = _radiator_only_asset(title)
        if asset.get("error"):
            return {key: value for key, value in asset.items() if key not in ("found", "id")}
        part_id = asset.get("id") if asset.get("found") else None
        if not part_id:
            return {
                "error": "model_not_found",
                "page_title": title,
                "message": "이 문서에는 색상을 설정할 공개 3D 모델이 없습니다.",
            }
    if part_id in {".", ".."} or "/" in part_id:
        return {"error": "invalid_part_id"}
    path = f"/models/{quote(part_id, safe='')}"
    detail = request(path)
    if detail.get("error"):
        return detail
    if named and not _same_title(detail.get("wikiTitle"), title):
        return {
            "error": "page_title_mismatch",
            "part_id": part_id,
            "wiki_title": detail.get("wikiTitle"),
            "message": "part_id의 모델이 이 문서의 모델이 아닙니다. 대상을 다시 확인하세요.",
        }
    body = {
        "finishes": [] if clear else (finishes or []),
        "fixedParts": [] if clear else (fixed_parts or []),
        "clear": bool(clear),
    }
    result = request(path + "/finishes", "PUT", headers=headers, json=body)
    if result.get("error"):
        return {"updated": False, "page_title": title, "part_id": part_id, **result}
    if result.get("partId") != part_id or not isinstance(result.get("finishes"), list):
        return {"updated": None, "page_title": title, "part_id": part_id, **_outcome_unknown()}
    return {
        "updated": True,
        "page_title": title,
        "part_id": part_id,
        "cleared": bool(clear),
        "source": result.get("source"),
        "default_finish": result.get("defaultFinish"),
        "finishes": result.get("finishes"),
        "fixed_parts": result.get("fixedParts") or [],
        "message": (
            "커스텀 색상 오버라이드를 해제해 GLB/위키 기본 팔레트로 되돌렸습니다."
            if clear
            else f"색상 {len(result['finishes'])}종이 즉시 공개 카탈로그에 반영되었습니다."
        ),
    }


def _upload_session(session, title, category):
    if _invalid_title(title):
        return {"error": "invalid_page_title"}
    headers, err = _approved_headers(session)
    if err:
        return err
    created = _post(
        "/upload-sessions",
        headers,
        json={"wikiTitle": title, "category": category},
    )
    if created.get("error"):
        return created
    fields = ("sessionId", "token", "expiresAt", "wikiTitle", "category")
    urls = ("validateUrl", "convertUrl", "submitUrl")
    if not all(isinstance(created.get(key), str) for key in fields + urls):
        return {"error": "studio_invalid_response"}
    options = (
        f"--category {category} --title {shlex.quote(created['wikiTitle'])}"
        f" --url {shlex.quote(_public_root())}"
    )
    return {
        **{key: created[key] for key in fields},
        **_public_urls(created, *urls),
        "cliHint": (
            "export SFFWIKI_TOKEN='<token>'; "
            f"python3 sffwiki_studio_cli.py validate model.glb {options} && "
            f"python3 sffwiki_studio_cli.py push model.glb {options} --draft"
        ),
    }


class CaseFinishSpec(TypedDict, total=False):
    label: Required[str]
    albedoHex: Required[str]
    id: str
    swatchHex: str
    secondaryHex: str
    railHex: str
    metalness: float
    roughness: float
    isTwoTone: bool
    secondaryMetalness: float
    secondaryRoughness: float


class CaseFixedPartSpec(TypedDict, total=False):
    role: Required[str]
    hex: Required[str]
    label: str
    materialMatch: list[str]


class LoftSectionSpec(TypedDict):
    y_mm: float
    profile: list[list[float]]


class ShapeSpec(TypedDict, total=False):
    kind: Required[Literal["box", "cylinder", "torus", "cone", "extrude", "loft", "marker"]]
    name: Required[str]
    center: Required[list[float]]
    size: list[float]
    rotation: list[float]
    repeat: int
    step: list[float]
    pivot: list[float]
    angular_step: list[float]
    tube_mm: float | None
    top_ratio: float | None
    profile: list[list[float]] | None
    sections: list[LoftSectionSpec] | None
    operation: Literal["add", "subtract"]
    target: str | None
    extras: dict[str, str | int | float | bool | list[int] | list[float]]
    bevel: float
    color: str
    material: str
    metallic: float | None
    roughness: float | None
    opacity: float | None
    emissive_strength: float | None
    perf_pattern: Literal["hex", "round", "slot"] | None
    perf_pitch_mm: float | None
    perf_open_ratio: float | None


def register_tools(mcp):
    @mcp.tool(annotations=context.WRITE_NEW)
    async def generate_3d_model(
        page_title: str,
        category: str,
        shapes: list[ShapeSpec],
        publish: bool = False,
        mount_interface: str | None = None,
        chassis_layout: Literal["direct", "sandwich"] | None = None,
        finishes: list[CaseFinishSpec] | None = None,
        fixed_parts: list[CaseFixedPartSpec] | None = None,
    ):
        """Approved SFFWiki members (and admins). Render a Mechanical Datum v2 GLB + hero & 6-view WebP inspection sheet in Blender from mm shapes (glTF axes: +Y up, +Z front, -X window).
        Purpose: Build Studio is an interactive 3D SFF PC assembly simulator. Model ONLY the single standalone part (or EMPTY case chassis) with high visual craftsmanship and faithful detail across every visible surface and visible interior structure—it snaps onto other real parts at runtime.
        Quality & detail: Take sufficient time and prioritize genuine 3D craftsmanship—do NOT rush or settle for crude blockouts or flat texture stand-ins. First collect and visually inspect ALL required reference angles in modelingRules.requiredReferenceViews (official galleries, manuals, teardown reviews—never guess from one thumbnail or fabricate unseen critical faces; if a critical view is missing after searching, tell the user or pause instead of guessing). Model structural form and relief in real 3D geometry across EVERY visible angle: wrapped sheet-metal/aluminum panel flanges with 0.5-1.0 mm shadow gaps (not thin flat plates), curved profiles, chamfers/bevels, recessed outer-shell I/O cutouts revealing the dark inner chassis and metallic ports/buttons, large grilles/louvers/cutouts, true-scale feet/thumbscrews (mark `extras.excludeFromBodyBounds=true` when excluded from stated body dimensions), fasteners, heatsink fins, heatpipes, sculpted fan blades, and large mesh-visible interior silhouettes (mobo backplate cutout, ventilated PSU cradle, radiator bay/crossbar, floor vents, PCIe brackets; zero Z-fighting). Work clay-first with clear material-tier contrast (anodized exterior vs powder-coated interior, brass standoffs, nickel USB/IEC contacts, 0.1-0.3 mm raised badge lettering) and never photo-bash product photos; clean 2048-4096px textures are fine for PCB silkscreen, rating plates, or woodgrain. Physically open every port/slot with nothing blocking it (craftsmanshipRules.portsAndSlots), and keep ARGB blades/diffusers in their LED-off color with SFF_LED_ARGB only on lit zones. Keep logos/labels crisp and right-side-up in +Y-up glTF space (e.g., PSU side/modular labels upright despite -Y fan grille).
        STRICTLY FORBIDDEN (do NOT model): power/PCIe/24-pin/fan/internal cables, AIO hoses (routed at runtime), an AIO radiator/fans inside aio or a waterblock inside aio_rad (publish the two halves as separate models of the same page), other hardware inside a case (no mobo/GPU/PSU/cooler/RAM/fans), hidden internal PCB/capacitors/wiring, or dense 3D-punched micro-perforation hole arrays (use flat SFF_Perf_Mesh / SFF_Case_Fixed_Mesh with perf_pattern ONLY for fine perf sheets—model large grilles, louvers, vents, and recessed ports as real 3D geometry).
        Categories & datum origins (0,0,0 = mate_primary, auto-embedded with mount_interface; call get_3d_model_info(page_title, category=...) first to read exact originCheck bounds, requiredReferenceViews, craftsmanshipRules, standardSocketPoses, visualFitCheck and noManualFallbackRules):
        - Case motion is mandatory from the first design, including externally uploaded GLBs. Model each removable panel as an independent visible mesh group, carrying its trim, fasteners and I/O with it. Never bake the sides into the frame. On EVERY additive case shape (or the enclosing GLB node) set extras {part:1,label:"Left panel",panelRole:"left",travelSpace:"gltf",travel:[-140,0,0]} (example in mm). Share a positive integer part and identical motion only within a rigid assembly. Use left -X and right +X (both required for ordinary cases; only a one-piece lift-off enclosure uses shell +Y part 4 with rear -Z part 5 instead), front +Z, rear -Z, top +Y, bottom -Y, fixed [0,0,0] for stationary structure, internal for brackets. Use only the outward axis per panel (>1 to 5000 mm). Preserve actual construction and use the same groups across finishes. Verify bilateral opening, closing, exploded travel and return before publishing.
        - case: center X=0/Z=0 symmetrically with feet bottom minY=0, detailed empty chassis (sculpted/beveled panels, visible interior spine/tray/brackets, PCIe slot bay, front/rear I/O & power button, feet, panel seams/trim/cutouts) + socket_mobo_itx (std left-window rot [0,-90,90], inverted [-90,-90,0]), 1+ socket_gpu_* (REQUIRED: one per physical GPU mount position/orientation with mountInterface "pcie.x16.v1" and optional label; GPU axes: -Z bracket, +Z length, -X height, -Y fans, +Y backplate; direct horizontal rot [0,0,0] at [bx-8.64, by-159, bz+88.5] from std mobo, sandwich fans +X rot [0,0,90], fans -X rot [0,0,-90]), socket_psu_sfx/atx (rear fan-down rot [0,0,0], front hanging fan-right [0,-90,90]), every physical fan mount as socket_fan_<zone>_<n> (top [180,0,0] | bottom [0,0,0] | rear [90,0,0] | front [-90,0,0] | side_left [0,0,-90] | side_right [0,0,90], +Y inward, mountInterface "fan.<size>.v1", optional sizes_mm/default_dir/max_thickness_mm) + socket_rad_top when radiator-capable. Set chassis_layout="sandwich" when the GPU sits behind the motherboard on a riser, "direct" when it plugs straight into the board.
        - gpu: PCIe goldfinger at (0,0,0) (-Z bracket at -87.5 mm, +Z length to L-87.5, -X height with goldfinger edge +2.7 mm, -Y fan/shroud thickness, +Y backplate 3-4 mm); include sculpted shroud with fan cutouts, fan hubs+blades, fin stack, heatpipes, I/O bracket, backplate vents, port_12v2x6/port_pcie8.
        - mobo: rear-I/O standoff corner at (0,0,0) (PCB underside Y=0, +X front, +Y components, +Z expansion); PCB, VRM/M.2 heatsinks, rear I/O, slots + standard sockets (socket_cooler_cpu [88,9.64,72] rot [0,90,0], socket_dimm_1/2 [137/145,6.14,74.5] rot [0,-90,0], socket_gpu_pcie [88.5,8.64,159] rot [-90,0,-90], port_atx24 [162.4,14.34,39]).
        - cooler: IHS contact center at (0,0,0) (minY=0, +Y height, -Z exhaust); coldplate, heatpipes, fin stack, fan.
        - aio: coldplate center at (0,0,0) (minY=0, +Y height); waterblock/pump housing + barb fittings ONLY + port_tube_1, port_tube_2 (>= 2 mm apart, default 14 mm). Publish the radiator as aio_rad on the same page_title.
        - aio_rad: AIO radiator + its fans, WITHOUT waterblock or hoses; mounting screw face center at (0,0,0) (Y=0, body and fans +Y, length along Z) + port_rad_1, port_rad_2 at the hose fittings (>= 2 mm apart); set mount_interface ("rad.120.v1"|"rad.140.v1"|"rad.240.v1"|"rad.280.v1"|"rad.360.v1"|"rad.420.v1", default 240). It joins the AIO already on that page and never replaces its waterblock; both have their own revisions.
        - psu: AC inlet screw face center at (0,0,0) (Z=0, +Z depth, centerX/Y~=0, +Y top, -Y fan grille); set mount_interface ("psu.sfx.v1"|"psu.atx.v1"|"psu.flex_atx.v1"|"psu.tfx.v1"); chamfered body, recessed fan+grille, AC inlet/switch, modular port sockets (port_atx24, port_gpu_pwr).
        - ram: single DIMM bottom center at (0,0,0) (Y=0, +Y height, sizeZ <= 12 mm); PCB, gold contacts, sculpted heatspreader, optional RGB bar.
        - fan_top/fan_rear: mounting face center at (0,0,0) (Y=0, +Y thickness/exhaust); set mount_interface ("fan.120.v1"|"fan.140.v1"|"fan.92.v1"|"fan.80.v1"|"fan.180.v1"); beveled frame, 4 struts, hub, 7-9 angled blades.
        No-manual fallback rules (evidence order: official manual/drawing -> multi-angle & interior photos -> SFFWiki infobox specs -> PC mechanical fallback; never invent arbitrary disconnected positions): anchor case mobo/GPU to visible rear I/O cutout (158.75x44.45 mm) & PCIe bay (20.32 mm pitch) with 6-7 mm standoffs; in direct cases derive socket_gpu_pcie strictly from socket_mobo_itx offset; in sandwich cases split interior width by maxCoolerHeightMm + 10 mm vs maxGpuThicknessMm + 2-4 mm to place the spine; place PSU from visible AC inlet/bracket else rear-bottom (direct) or front bay ahead of mobo (sandwich); place fans 1-3 mm inside their mounting wall coplanar on one line at fan-diameter pitch for automatic rail inference; verify 2-5 mm clearance with zero part/wall overlap.
        Shape fields (up to 800 expanded; coords within ±5000 mm): kind (box|cylinder|torus|cone|extrude|loft|marker), name, center/size [x,y,z] mm, rotation [rx,ry,rz] Euler XYZ deg in glTF space.
        Axes: cylinder/cone/torus align along local +Y (cone base at -Y, top_ratio 0..1 scales +Y end; torus tube_mm < min(size[0],size[2])/2).
        extrude: non-self-intersecting 2D XZ profile [[x,z],...] mm centered on center with Y thickness size[1] (size[0]/size[2] unused).
        loft (curved or tapered bodies): sections [{y_mm,profile:[[x,z],...]},...], 2-32 cross-sections with strictly increasing y_mm relative to center (each within ±2000, span <= 2000, max 65536 loft vertices across expanded shapes), capped at both ends (size unused). Every profile needs the same vertex count (3-64), order and winding, because vertex i joins vertex i of the next section.
        operation ("add"|"subtract") + target (additive mesh name): use subtract ONLY for large openings (fan wells, case windows, large flow-through cutouts; max 32 subtract shapes / 64 boolean ops), never hole arrays.
        bevel mm, repeat+step or pivot+angular_step (for fins/blades/grilles; not allowed on markers), extras (case group or marker metadata; unique marker names; mate_primary reserved),
        material (SFF_Case_Primary|SFF_Case_Secondary recolor dynamically from official wiki `색상` finishes or custom finishes declared via `finishes`/`fixed_parts` or `mate_primary.extras.finishes`; SFF_Case_Fixed_* stays finish-invariant; SFF_Alu_Anodized_*|SFF_Heatsink_Fin_*|SFF_Copper_Pipe|SFF_Steel_Powder_*|SFF_PCB_Matte|SFF_Plastic_Matte_*|SFF_Glass_Smoke|SFF_Perf_Mesh|SFF_LED_Fixed_*|SFF_LED_ARGB),
        color (6 hex, avoid pure black), optional metallic/roughness/opacity/emissive_strength.
        perf_pattern (hex|round|slot) cuts real-scale see-through holes into a mesh panel by texture: perf_pitch_mm = hole center distance (1-50, default 4), perf_open_ratio = open area (strictly between 0.05 and 0.95, round/slot max 0.9, default 0.32). Use it with SFF_Perf_Mesh / SFF_Case_Fixed_Mesh on flat, axis-aligned panels (turn them with rotation); not on markers or subtract shapes. Always surround the perforated inner sheet with solid border strips/frame margins matching the real panel—never run perforations edge-to-edge.
        Workflow: NEVER set publish=true on an uninspected first render—call with publish=false first, carefully compare the returned 6-view inspection sheet (3/4 views + straight front/rear/side) + metrics/validation against real photos (never stop at a rough first pass just because validation passes), and batch all visual fixes into at most 2 refinement passes until proportions, curves, and details are faithful; only then call register_3d_model(job_id=...).
        The response's existing_model tells whether the product already has a model (new vs update). To improve an existing model, GET its renderJobId design if provided, then re-render.
        publish=true publishes immediately (approved members & admins, validation must pass; a missing wiki page is created as a minimal draft). MCP requires approved SFFWiki membership. Pending accounts submit for review through /build-studio/?mode=submit."""
        session = await run_sync(context._write_session)
        result = await run_sync(
            lambda: _render(
                session,
                page_title,
                category,
                shapes,
                publish,
                mount_interface,
                chassis_layout,
                finishes,
                fixed_parts,
            )
        )
        sheet = result.pop("inspection_sheet", None)
        preview = result.pop("preview", None)
        image = sheet or preview
        output = [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
        if image:
            output.append(ImageContent(type="image", mimeType="image/webp", data=image))
        return output

    @mcp.tool(annotations=context.WRITE_PUBLISH, meta={"openai/fileParams": ["model", "preview"]})
    async def register_3d_model(
        page_title: str,
        category: str,
        model: context.ChatGPTFile | None = None,
        preview: context.ChatGPTFile | None = None,
        job_id: str | None = None,
        publish: bool = False,
        submission_type: Literal["new", "update"] | None = None,
        license: str = "CC-BY-4.0",
    ) -> dict:
        """Register a 3D model in Build Studio from your own job_id from generate_3d_model, or from a host-attached GLB (+ optional preview) in MCP clients that support file parameters. For local .glb/.blend files in CLI/desktop MCP clients (Claude, Codex, Cursor, etc.), use create_model_upload_session instead of passing file contents through chat.
        Case motion is mandatory from the first design, including externally uploaded GLBs. Model each removable panel as an independent visible mesh group, carrying its trim, fasteners and I/O with it. Never bake the sides into the frame. On EVERY additive case shape (or the enclosing GLB node) set extras {part:1,label:"Left panel",panelRole:"left",travelSpace:"gltf",travel:[-140,0,0]} (example in mm). Share a positive integer part and identical motion only within a rigid assembly. Use left -X and right +X (both required for ordinary cases; only a one-piece lift-off enclosure uses shell +Y part 4 with rear -Z part 5 instead), front +Z, rear -Z, top +Y, bottom -Y, fixed [0,0,0] for stationary structure, internal for brackets. Use only the outward axis per panel (>1 to 5000 mm). Preserve actual construction and use the same groups across finishes. Verify bilateral opening, closing, exploded travel and return before publishing.
        Approved SFFWiki members and admins: publish=true publishes immediately (Datum v2 validation must pass; if the wiki page is missing a minimal draft page is created with your account). publish=false sends it to the review queue.
        MCP requires approved SFFWiki membership. Pending accounts submit for review through /build-studio/?mode=submit.
        An AIO has two models on one page: category "aio" (waterblock) and "aio_rad" (radiator + fans). Register each separately; neither replaces the other.
        submission_type: "new" for a product without a 3D model, "update" to improve/replace an existing model (omit to auto-detect). license: CC-BY-4.0 | CC0-1.0 | SFFWIKI-COMMUNITY."""
        session = await run_sync(context._write_session)
        return await run_sync(
            lambda: _register(
                session,
                page_title,
                category,
                model,
                preview,
                job_id,
                publish,
                submission_type,
                license,
            )
        )

    @mcp.tool(annotations=context.READ_ONLY)
    async def get_3d_model_info(title: str, category: Category | None = None) -> dict:
        """Look up the Build Studio 3D model of a product by its SFFWiki page title or alias, AND retrieve SFFWiki modeling rules.
        ALWAYS call before generating or uploading (pass category when creating a new model) to check new vs update and get the category's specRules (originSummary, orientationSummary, originCheck bounds, requiredNodes, optionalNodes, mountInterfaces, budgets) and modelingRules (coordinateNotes, requiredReferenceViews, craftsmanshipRules, standardSocketPoses Euler XYZ deg, visualFitCheck for case/mobo, matingRelationships, referenceDimensionsMm, and noManualFallbackRules for placing components when no official manual/drawing exists).
        Returns found, glbUrl, previewUrl, dimensionsMm, mountInterface, requiredNodes, source (seed|community), owner, activeRevision, revisionCount, recentRevisions, specRules and modelingRules; cases (and parts that have them) also return finishes and fixedParts; AIO coolers also return radiatorGlbUrl, radiatorActiveRevision and radiatorRevisionCount. Pass category="aio_rad" to get the rules, mountInterface and recentRevisions of the radiator instead of the waterblock (radiatorGlbUrl null = no radiator yet, publish it as new); or {found: false, title} (plus category, specRules and modelingRules when category is given) when the product has no 3D model yet."""
        await run_sync(context._session)
        return await run_sync(_model_info, title, category)

    @mcp.tool(annotations=context.WRITE_REPLACE)
    async def delete_3d_model(
        page_title: str,
        slot: Literal["all", "primary", "radiator"] = "all",
        reason: str = "",
        part_id: str | None = None,
        dry_run: bool = True,
    ) -> dict:
        """Remove a product's published 3D model from the public Build Studio catalog WITHOUT deleting its wiki page. Only for an explicit user request to delete or unlist that model.
        Default dry_run=true changes nothing and shows the model, its owner and slots_to_remove; confirm the target with the user, then call again with dry_run=false. Only deleted=true confirms removal; on studio_outcome_unknown check get_3d_model_info before any retry.
        slot: "primary" (every model; for an AIO its waterblock), "radiator" (the AIO's aio_rad model) or "all". part_id: only when several variants share the page (id from get_3d_model_info). reason: short note, at most 500 characters.
        Members can delete only their own community models; if one had replaced an official model, the official one is served again (unlisted_from_catalog=false). Admins can delete any model. Files and revision history are kept: publishing a new model, or an admin rollback, lists it again.
        To delete the wiki page as well, use delete_wiki_page with catalog_part_id instead."""
        session = await run_sync(context._write_session)
        return await run_sync(_delete_model, session, page_title, slot, reason, part_id, dry_run)

    @mcp.tool(annotations=context.WRITE_REPLACE)
    async def set_case_finishes(
        page_title: str,
        finishes: list[CaseFinishSpec] | None = None,
        fixed_parts: list[CaseFixedPartSpec] | None = None,
        clear: bool = False,
        part_id: str | None = None,
    ) -> dict:
        """Set or clear custom/two-tone color finishes for a published case OR part (system fan, CPU cooler, AIO, GPU, RAM, PSU, motherboard) in Build Studio WITHOUT re-uploading the GLB or changing backend code. Changes apply immediately to the live catalog.
        Use when a product has official multi-color or two-tone editions (e.g. Snow White, Panda, Matcha, Strawberry Milk). Cases recolor SFF_Case_Primary (albedoHex) and SFF_Case_Secondary (secondaryHex); parts can optionally name recolorable materials SFF_Part_Primary (albedoHex), SFF_Part_Secondary (secondaryHex) and SFF_Part_Accent (railHex), and finish-invariant ones SFF_Part_Fixed_*. Alternatively, embed the same `finishes` / `fixedParts` arrays directly in `mate_primary.extras` inside the case or part GLB before uploading.
        finishes: 1-16 items with required `label` and `albedoHex` (`#rrggbb`), plus optional `id` (auto-slugged), `swatchHex`, `secondaryHex`, `railHex`, `metalness` (0..1), `roughness` (0..1), `isTwoTone`.
        fixed_parts: optional 0-8 finish-invariant materials (`role`, `hex`, optional `label`, `materialMatch`).
        clear=true removes the API override and restores finishes from the GLB or wiki infobox.
        Members can update only their own community model; admins can update any model."""
        session = await run_sync(context._write_session)
        return await run_sync(
            _set_case_finishes, session, page_title, finishes, fixed_parts, clear, part_id
        )

    @mcp.tool(annotations=context.WRITE_NEW)
    async def create_model_upload_session(title: str, category: Category) -> dict:
        """Open a 15-minute upload session so a local .glb/.blend file can be validated, converted and submitted directly to Build Studio over HTTP, without passing the file through chat.
        For an AIO, open one session per half: category "aio" (waterblock) and "aio_rad" (radiator + fans), both with the same title.
        For multi-color or two-tone products, assign `SFF_Case_Primary` (exterior) and `SFF_Case_Secondary` (interior/frame) materials on cases, or optionally `SFF_Part_Primary`, `SFF_Part_Secondary`, `SFF_Part_Accent` (recolorable) and `SFF_Part_Fixed_*` (finish-invariant) on parts (fans, CPU coolers, AIOs, GPUs, RAM, PSUs, etc.), and declare the official palette in `mate_primary.extras.finishes` (1-16 entries: `{label, albedoHex, secondaryHex?, railHex?, swatchHex?, metalness?, roughness?, isTwoTone?}`) and optional `mate_primary.extras.fixedParts`, or update an already-published case or part via `set_case_finishes`—no server code edit is needed.
        Approved SFFWiki members and admins. The returned token acts as the user's account but only for this wiki page and category; it is a secret, so use it only for these uploads and never publish it.
        Local Blender craftsmanship standard (call get_3d_model_info(title, category) first for full specRules & modelingRules):
        - Reference sufficiency: Collect and visually inspect every angle in modelingRules.requiredReferenceViews (official galleries, manuals, teardown reviews) BEFORE modeling. Never fabricate unseen critical faces with "reconstructed" or "illustrative" guesses—tell the user what view is missing or pause instead of shipping guessed geometry.
        - Real 3D geometry, panel craft & upright labels: Model wrapped sheet-metal/aluminum panel flanges (8-15 mm wrap depth) with 0.5-1.0 mm shadow gaps and crisp ~35-40 deg edge-split smoothing, outer-shell negative cutouts for recessed I/O strips revealing the dark inner chassis, large mesh-visible interior silhouettes (craftsmanshipRules.interiorSilhouettes: mobo backplate cutout, PSU cradle vents, radiator bay, floor slots, PCIe brackets; omit tiny hidden clips/threads), grilles/louvers, heatsink fins, heatpipes, sculpted fan blades, chamfers/bevels, and material-tier accents (brass standoffs, nickel USB/IEC contacts, 0.1-0.3 mm raised nameplate lettering). Match real perforation diameter, pitch, and solid 4-side border margins around SFF_Perf_Mesh (never edge-to-edge holes or dense 3D-punched hole arrays). Work clay-first and never photo-bash product photos; clean 2048-4096px textures are fine for PCB silkscreen, rating plates, or woodgrain. Physically open every port/slot (craftsmanshipRules.portsAndSlots); keep ARGB blades in their LED-off color with SFF_LED_ARGB only on lit zones. Model protruding feet, rear thumbscrews, PCI retaining lips, handles, brackets, or knobs at true scale and set node extras.excludeFromBodyBounds=true when excluded from stated dimensions. When converting official STEP/CAD (craftsmanshipRules.cadImportHygiene), replace 3D micro-perforations with 2D alpha masks, decimate tiny high-poly fasteners, and fix missing/duplicate solids (e.g., IEC pins, empty jacks, overlapping risers). Verify every text/label reads upright and unmirrored in Build Studio's +Y-up glTF view (e.g., PSU side/modular labels upright despite -Y fan grille). Re-import the exported GLB, render multi-angle QA views, and self-refine until faithful—never treat validation PASS as visual completion.
        - Visual test-fit (case & mobo): Before final export, fetch live Build Studio reference part GLBs via get_3d_model_info (see modelingRules.visualFitCheck.canonicalReferenceParts), snap them onto your socket_* Empties in a temporary Blender scene, render open-panel assembled views to visually confirm flush I/O/PCIe alignment, airflow direction, and zero clipping/reversed parts, then export ONLY the standalone empty case or board (zero test parts).
        Send multipart/form-data with "Authorization: Bearer <token>": validateUrl (file=.glb, category), convertUrl (file=.blend/.fbx/.obj/.stl/.ply/.gltf, category; returns a GLB), submitUrl (file=.glb, category, wikiTitle exactly as returned here, draft=true for a private draft). Validate and fix as often as needed before the session expires; cliHint shows the same with the SFFWiki Studio CLI.
        Submitting without draft=true publishes immediately, except that replacing another member's model goes to review. The wiki page must exist before publishing (save_wiki_page)."""

        def create():
            session = context._write_session()
            context._account_owner(session)
            return _upload_session(session, title, category)

        return await run_sync(create)
