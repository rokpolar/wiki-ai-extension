"""Minimal Build Studio MCP tools: generate_3d_model and register_3d_model."""

import json
import os
import re
from typing import Literal, Required
from urllib.parse import quote

import requests
from mcp.types import ImageContent, TextContent
from typing_extensions import TypedDict

from app.core.async_io import run_sync
from app.images.files import download_chatgpt_image
from app.integrations.http import FetchError, fetch
from app.integrations.mediawiki import MediaWikiError, WikiApi, WikiApiError
from app.mcp_server import context


def request(path, method="GET", timeout=60, **kwargs):
    base = os.getenv("STUDIO_API_URL", "https://sffwiki.org/build-studio/api/studio")
    try:
        response = requests.request(
            method, base.rstrip("/") + path, timeout=timeout, allow_redirects=False, **kwargs
        )
    except requests.RequestException:
        return {"error": "studio_unavailable"}
    try:
        result = response.json()
    except ValueError:
        result = None
    if not isinstance(result, dict):
        return {"error": "studio_invalid_response", "status": response.status_code}
    if not 200 <= response.status_code < 300:
        return {
            "error": "studio_request_failed",
            "status": response.status_code,
            "detail": result.get("detail", ""),
        }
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


def _invalid_title(title):
    if not isinstance(title, str) or re.search(r"[\x00-\x1f\x7f-\x9f|]", title):
        return True
    normalized = " ".join(title.replace("_", " ").split())
    prefix, sep, _ = normalized.partition(":")
    return not normalized or (sep and (not prefix.strip() or prefix.strip().casefold() in _BLOCKED))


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
    token = os.getenv("STUDIO_SERVICE_TOKEN")
    if not token:
        return None, {"error": "studio_service_unconfigured"}
    return {"X-Studio-Service-Token": token, **_on_behalf(session)}, None


def _submission_headers(session, publish):
    """Approved members may publish immediately; pending accounts use the Build Studio web upload."""
    if _is_pending(session):
        return None, {
            "error": "approval_pending",
            "message": "SFFWiki 가입 승인 대기(pending) 계정은 Build Studio 웹 업로드(/build-studio/?mode=submit)로 검수 제출하세요.",
        }
    return _studio_headers(session)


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
    axes = {"shell": (1, 1), "left": (0, -1), "right": (0, 1), "front": (2, 1), "rear": (2, -1),
            "top": (1, 1), "bottom": (1, -1)}
    for shape in shapes:
        if shape["kind"] == "marker" or shape.get("operation") == "subtract":
            continue
        e = shape.get("extras", {})
        part, role, t = e.get("part"), e.get("panelRole"), e.get("travel")
        name = shape["name"]
        if (type(part) is not int or not 0 < part <= 9007199254740991 or not isinstance(role, str)
                or not isinstance(e.get("label"), str) or not e["label"].strip()
                or e.get("travelSpace") != "gltf" or not isinstance(t, list)
                or len(t) != 3 or any(type(x) not in (int, float) or not abs(x) <= 5000 for x in t)):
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
        if roles.get(4) != "shell" or roles.get(5) != "rear" or {"left", "right"}.intersection(roles.values()):
            return "Lift-off enclosure requires shell part 4 and rear part 5 instead of side panels"
    elif not {"left", "right"}.issubset(roles.values()):
        return "Separate left (-X) and right (+X) panel groups are required"


def _render(session, page_title, category, shapes, publish, mount_interface=None):
    if _invalid_title(page_title):
        return {"error": "invalid_page_title"}
    headers, err = _submission_headers(session, publish)
    if err:
        return err
    if publish:
        page = _verify_page(page_title, category, headers)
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
    rendered = request("/render", "POST", headers=headers, json=payload)
    if publish and rendered.get("status") == "ready":
        if not (rendered.get("validation") or {}).get("eligible"):
            rendered["publish_blocked"] = True
        else:
            submission = _register(
                session, page_title, category, None, None, rendered["job_id"], True
            )
            if submission.get("error"):
                return submission
            rendered["submission"] = submission
    return rendered


def _submit(session, page_title, category, headers, publish, path, **kwargs):
    if publish:
        page = _verify_page(page_title, category, headers)
        if page.get("error"):
            return page
    result = request(path, "POST", headers=headers, **kwargs)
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
        if not page.get("exists"):
            return {"error": "wiki_unavailable"}
        result = request(path, "POST", headers=headers, **kwargs)
    result.pop("previewThumbnail", None)
    return result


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
    headers, err = _submission_headers(session, publish)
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
        glb = fetch(model.download_url, timeout=25, max_bytes=15 * 1024 * 1024)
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
            image = download_chatgpt_image(preview.model_dump())
            fields["previewThumbnail"] = f"data:{image['mime']};base64,{image['base64']}"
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


class ShapeSpec(TypedDict, total=False):
    kind: Required[Literal["box", "cylinder", "torus", "cone", "extrude", "marker"]]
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


def register_tools(mcp):
    @mcp.tool(annotations=context.WRITE_NEW)
    async def generate_3d_model(
        page_title: str,
        category: str,
        shapes: list[ShapeSpec],
        publish: bool = False,
        mount_interface: str | None = None,
    ):
        """Approved SFFWiki members (and admins). Render a Mechanical Datum v2 GLB + hero & 6-view WebP inspection sheet in Blender from mm shapes (glTF axes: +Y up, +Z front, -X window).
        Purpose: Build Studio is an interactive 3D SFF PC assembly simulator. Model ONLY the single standalone part (or EMPTY case chassis) with high visual craftsmanship and faithful detail across every visible surface and visible interior structure—it snaps onto other real parts at runtime.
        Quality & pacing: Take sufficient time—do NOT rush or cut corners to finish quickly. Research multi-angle official photos and manuals (never guess from a single thumbnail; if a source page is blocked or yields no images, check alternate official sources) and capture full detail across EVERY visible surface (curves, contours, seams, recesses, cutouts, alignment, proportions, surface finishes). Avoid crude blockouts, flat stand-ins for curved surfaces, misaligned seams, or coplanar/Z-fighting overlaps.
        STRICTLY FORBIDDEN (do NOT model): power/PCIe/24-pin/fan/internal cables, AIO hoses/radiator/fans (aio = CPU waterblock/pump ONLY), other hardware inside a case (no mobo/GPU/PSU/cooler/RAM/fans), hidden internal PCB/capacitors/wiring, or 3D-punched mesh hole arrays (use flat SFF_Perf_Mesh / SFF_Case_Fixed_Mesh).
        Categories & datum origins (0,0,0 = mate_primary, auto-embedded with mount_interface):
        - Case motion is mandatory from the first design, including externally uploaded GLBs. Model each removable panel as an independent visible mesh group, carrying its trim, fasteners and I/O with it. Never bake the sides into the frame. On EVERY additive case shape (or the enclosing GLB node) set extras {part:1,label:"Left panel",panelRole:"left",travelSpace:"gltf",travel:[-140,0,0]} (example in mm). Share a positive integer part and identical motion only within a rigid assembly. Use left -X and right +X (both required for ordinary cases; only a one-piece lift-off enclosure uses shell +Y part 4 with rear -Z part 5 instead), front +Z, rear -Z, top +Y, bottom -Y, fixed [0,0,0] for stationary structure, internal for brackets. Use only the outward axis per panel (>1 to 5000 mm). Preserve actual construction and use the same groups across finishes. Verify bilateral opening, closing, exploded travel and return before publishing.
        - case: minY=0, empty chassis/panels/frame/feet/I/O + socket_mobo_itx, socket_psu_sfx/atx, socket_fan_*.
        - gpu: PCIe goldfinger (-Z bracket, +Z length, -X height, -Y fan/shroud thickness, +Y backplate); include sculpted shroud with fan cutouts, fan hubs+blades, fin stack, heatpipes, I/O bracket, backplate vents, port_12v2x6/port_pcie8.
        - mobo: rear-I/O standoff corner (Y=0, +X front, +Z slots); PCB, VRM/M.2 heatsinks, rear I/O, slots + socket_cooler_cpu, socket_dimm_1, socket_gpu_pcie, port_atx24.
        - cooler: IHS contact Y=0 (+Y height, -Z exhaust); coldplate, heatpipes, fin stack, fan.
        - aio: coldplate Y=0 (+Y height); waterblock/pump housing + barb fittings ONLY + port_tube_1, port_tube_2.
        - psu: AC inlet screw face Z=0 (+Z depth, -Y fan grille); set mount_interface ("psu.sfx.v1"|"psu.atx.v1"|"psu.flex_atx.v1"); chamfered body, recessed fan+grille, AC inlet/switch, modular port sockets (port_atx24, port_gpu_pwr).
        - ram: single DIMM bottom Y=0 (+Y height); PCB, gold contacts, sculpted heatspreader, optional RGB bar.
        - fan_top/fan_rear: mounting face Y=0 (+Y thickness); set mount_interface ("fan.120.v1"|"fan.140.v1"|"fan.92.v1"); beveled frame, 4 struts, hub, 7-9 angled blades.
        Shape fields (up to 800 expanded; coords within ±5000 mm): kind (box|cylinder|torus|cone|extrude|marker), name, center/size [x,y,z] mm, rotation [rx,ry,rz] Euler XYZ deg in glTF space.
        Axes: cylinder/cone/torus align along local +Y (cone base at -Y, top_ratio 0..1 scales +Y end; torus tube_mm < min(size[0],size[2])/2).
        extrude: non-self-intersecting 2D XZ profile [[x,z],...] mm centered on center with Y thickness size[1] (size[0]/size[2] unused).
        operation ("add"|"subtract") + target (additive mesh name): use subtract ONLY for large openings (fan wells, case windows, large flow-through cutouts; max 32 subtract shapes / 64 boolean ops), never hole arrays.
        bevel mm, repeat+step or pivot+angular_step (for fins/blades/grilles; not allowed on markers), extras (case group or marker metadata; unique marker names; mate_primary reserved),
        material (SFF_Case_Primary|SFF_Case_Secondary recolor dynamically from official wiki `색상` finishes; SFF_Case_Fixed_* stays finish-invariant; SFF_Alu_Anodized_*|SFF_Heatsink_Fin_*|SFF_Copper_Pipe|SFF_Steel_Powder_*|SFF_PCB_Matte|SFF_Plastic_Matte_*|SFF_Glass_Smoke|SFF_Perf_Mesh|SFF_LED_Fixed_*|SFF_LED_ARGB),
        color (6 hex, avoid pure black), optional metallic/roughness/opacity/emissive_strength.
        Workflow: NEVER set publish=true on an uninspected first render—call with publish=false first, carefully compare the returned 6-view inspection sheet (3/4 views + straight front/rear/side) + metrics/validation against real photos (never stop at a rough first pass just because validation passes), and batch all visual fixes into at most 2 refinement passes until proportions, curves, and details are faithful; only then call register_3d_model(job_id=...).
        The response's existing_model tells whether the product already has a model (new vs update). To improve an existing model, GET its renderJobId design if provided, then re-render.
        publish=true publishes immediately (approved members & admins, validation must pass; a missing wiki page is created as a minimal draft). MCP requires approved SFFWiki membership. Pending accounts submit for review through /build-studio/?mode=submit."""
        session = await run_sync(context._write_session)
        result = await run_sync(
            lambda: _render(session, page_title, category, shapes, publish, mount_interface)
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
        """Register a 3D model in Build Studio from an uploaded GLB (+ optional preview) or your own job_id from generate_3d_model.
        Case motion is mandatory from the first design, including externally uploaded GLBs. Model each removable panel as an independent visible mesh group, carrying its trim, fasteners and I/O with it. Never bake the sides into the frame. On EVERY additive case shape (or the enclosing GLB node) set extras {part:1,label:"Left panel",panelRole:"left",travelSpace:"gltf",travel:[-140,0,0]} (example in mm). Share a positive integer part and identical motion only within a rigid assembly. Use left -X and right +X (both required for ordinary cases; only a one-piece lift-off enclosure uses shell +Y part 4 with rear -Z part 5 instead), front +Z, rear -Z, top +Y, bottom -Y, fixed [0,0,0] for stationary structure, internal for brackets. Use only the outward axis per panel (>1 to 5000 mm). Preserve actual construction and use the same groups across finishes. Verify bilateral opening, closing, exploded travel and return before publishing.
        Approved SFFWiki members and admins: publish=true publishes immediately (Datum v2 validation must pass; if the wiki page is missing a minimal draft page is created with your account). publish=false sends it to the review queue.
        MCP requires approved SFFWiki membership. Pending accounts submit for review through /build-studio/?mode=submit.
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
