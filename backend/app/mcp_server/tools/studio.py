"""Minimal Build Studio MCP tools: generate_3d_model and register_3d_model."""

import json
import os
import re

import requests
from mcp.types import ImageContent, TextContent

from app.core.async_io import run_sync
from app.images.files import download_chatgpt_image
from app.integrations.http import FetchError, fetch
from app.mcp_server import context


def request(path, method="GET", timeout=60, **kwargs):
    base = os.getenv("STUDIO_API_URL", "https://sffwiki.org/build-studio/api/studio")
    try:
        response = requests.request(method, base.rstrip("/") + path, timeout=timeout, allow_redirects=False, **kwargs)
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


def _admin_headers(session):
    if not session.is_admin:
        return None, {"error": "admin_required"}
    token = os.getenv("STUDIO_ADMIN_TOKEN")
    if not token:
        return None, {"error": "studio_admin_unconfigured"}
    return {"X-Studio-Admin-Token": token}, None


def _render(session, page_title, category, shapes, publish):
    headers, err = _admin_headers(session)
    if err:
        return err
    return request(
        "/render",
        "POST",
        headers=headers,
        json={"title": page_title, "category": category, "shapes": shapes, "publish": publish, "wait": True},
    )


def _register(session, page_title, category, model, preview, job_id, publish):
    if not model and not job_id:
        return {"error": "model_or_job_id_required"}
    headers = {}
    if publish or job_id:
        headers, err = _admin_headers(session)
        if err:
            return err
    if job_id:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,24}", job_id):
            return {"error": "invalid_job_id"}
        result = request(
            f"/render/{job_id}/register",
            "POST",
            headers=headers,
            json={"page_title": page_title, "category": category, "publish": publish},
        )
        result.pop("previewThumbnail", None)
        return result

    try:
        glb = fetch(model.download_url, timeout=25, max_bytes=15 * 1024 * 1024)
        if glb.status != 200 or glb.content[:4] != b"glTF":
            return {"error": "invalid_glb"}
        fields = {
            "wikiTitle": page_title,
            "category": category,
            "author": session.username,
            "autoApprove": str(publish).lower(),
        }
        if preview:
            image = download_chatgpt_image(preview.model_dump())
            fields["previewThumbnail"] = f"data:{image['mime']};base64,{image['base64']}"
    except (FetchError, ValueError):
        return {"error": "attachment_invalid_or_unavailable"}

    result = request(
        "/submissions",
        "POST",
        data=fields,
        headers=headers,
        files={"file": ("model.glb", glb.content, "model/gltf-binary")},
    )
    result.pop("previewThumbnail", None)
    return result


def register_tools(mcp):
    @mcp.tool(annotations=context.WRITE_NEW)
    async def generate_3d_model(
        page_title: str,
        category: str,
        shapes: list[dict],
        publish: bool = False,
    ):
        """Admin. Render a Mechanical Datum v2 GLB + WebP preview in Blender from mm shapes (glTF axes: +Y up, +Z front, -X window).
        Categories: case, gpu, mobo, cooler, aio, ram, psu, fan_top, fan_rear.
        Datum origins (0,0,0 = mate_primary, auto-embedded): case minY=0; psu AC screw face Z=0 (+Z depth, -Y fan);
        gpu PCIe goldfinger (-Z bracket, +Z length, -X height, -Y thickness); mobo rear-I/O standoff corner (Y=0, +X front, +Z slots);
        cooler/aio IHS contact Y=0 (+Y height); ram single DIMM bottom Y=0 (+Y height); fan mounting face Y=0 (+Y thickness).
        Each shape: kind (box|cylinder|torus|marker), name, center/size [x,y,z] mm, optional rotation deg,
        material (SFF_*), color (6 hex), bevel mm, tube_mm, repeat+step or pivot+angular_step, extras.
        Required 6-DoF markers: case (socket_mobo_itx + socket_psu_sfx/atx + socket_fan_*),
        mobo (socket_cooler_cpu, socket_dimm_1, socket_gpu_pcie), aio (port_tube_1, port_tube_2).
        Set publish=true to register and publish to Build Studio immediately."""
        session = await run_sync(context._write_session)
        result = await run_sync(lambda: _render(session, page_title, category, shapes, publish))
        preview = result.pop("preview", None)
        output = [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
        if preview:
            output.append(ImageContent(type="image", mimeType="image/webp", data=preview))
        return output

    @mcp.tool(annotations=context.WRITE_PUBLISH, meta={"openai/fileParams": ["model", "preview"]})
    async def register_3d_model(
        page_title: str,
        category: str,
        model: context.ChatGPTFile | None = None,
        preview: context.ChatGPTFile | None = None,
        job_id: str | None = None,
        publish: bool = False,
    ) -> dict:
        """Register a 3D model in Build Studio from an uploaded GLB (+ optional preview) or a job_id from generate_3d_model.
        Set publish=true (admin only) to publish immediately to the Studio catalog."""
        session = await run_sync(context._write_session)
        return await run_sync(lambda: _register(session, page_title, category, model, preview, job_id, publish))
