"""API-side helper: hand a modeling file to the shared Blender worker and wait for a GLB."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field

from ..config import StudioSettings
from .model_jobs import JobStorageUnavailable, check_job_space, enqueue_convert, wait_for_convert, worker_alive


class ConverterUnavailable(Exception):
    """The renderer worker is not running or did not finish in time."""


class ConvertedGlbTooLarge(Exception):
    """The exported GLB exceeds the submission limit."""


class ConversionFailed(Exception):
    """Blender could not import or export the file."""


@dataclass
class ConversionResult:
    glb: bytes
    report: dict = field(default_factory=dict)

    @property
    def auto_mate_primary(self) -> bool:
        return bool(self.report.get("autoMatePrimary"))


def check_gltf_self_contained(data: bytes) -> None:
    """Reject .gltf files that reference external files (only data: URIs are allowed)."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ConversionFailed("invalid .gltf JSON") from exc
    if not isinstance(doc, dict):
        raise ConversionFailed("invalid .gltf JSON")
    for key in ("buffers", "images"):
        for entry in doc.get(key) or []:
            uri = entry.get("uri") if isinstance(entry, dict) else None
            if uri is not None and not (isinstance(uri, str) and uri.startswith("data:")):
                raise ConversionFailed(".gltf must embed buffers/images as data: URIs (or upload .glb)")


def convert_to_glb(settings: StudioSettings, data: bytes, ext: str, category: str,
                   mount_interface: str = "") -> ConversionResult:
    root = settings.STUDIO_JOBS_DIR
    if not worker_alive(root):
        raise ConverterUnavailable("renderer not running")
    try:
        check_job_space(root, settings.STUDIO_JOBS_MIN_FREE_MB << 20)
    except JobStorageUnavailable as exc:
        raise ConverterUnavailable("no space for conversion jobs") from exc
    if ext == ".gltf":
        check_gltf_self_contained(data)
    job = enqueue_convert(root, data, ext, category, mount_interface)
    try:
        result = wait_for_convert(job, settings.STUDIO_CONVERT_TIMEOUT_SEC)
        if result is None:
            raise ConverterUnavailable("conversion timed out")
        if result.get("status") != "ready":
            raise ConversionFailed(str(result.get("reason") or "conversion failed")[:1200])
        output = job / "model.glb"
        if output.stat().st_size > settings.STUDIO_MAX_UPLOAD_BYTES:
            raise ConvertedGlbTooLarge
        glb = output.read_bytes()
        if glb[:4] != b"glTF":
            raise ConversionFailed("converted file is not a GLB")
        return ConversionResult(glb, result.get("report") or {})
    finally:
        shutil.rmtree(job, ignore_errors=True)
