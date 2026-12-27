"""Minimal file queue for offline Blender rendering."""
from contextlib import contextmanager
import fcntl
import json
import logging
import re
import secrets
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, field_validator, model_validator

from ..domain.models import (
    AssetCategory,
    CaseFinishSpec,
    CaseFixedPartSpec,
    ChassisLayout,
    normalize_case_finishes,
    normalize_case_fixed_parts,
)
from .submissions import _atomic_write

PREVIEW_QUEUE = "approval-previews"
CONVERT_QUEUE = "convert-jobs"
CONVERT_EXTENSIONS = (".blend", ".fbx", ".obj", ".stl", ".ply", ".gltf")
STUDIO_CONVERT_TIMEOUT_SEC = 45.0
WORKER_HEARTBEAT = ".renderer-heartbeat"
QUEUE_LOCK = ".render-queue.lock"

Point = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
Point2D = tuple[FiniteFloat, FiniteFloat]
MAX_COORD_MM = 5000.0
MAX_SUBTRACT_SHAPES = 32
MAX_SUBTRACT_EXPANDED = 128
MAX_BOOLEAN_OPS = 64
MAX_LOFT_VERTICES = 65536
MAX_LOFT_SPAN_MM = 2000.0
# Round and slotted holes run into each other above this; only hexagons can tile up to the field limit.
MAX_ROUNDED_OPEN_RATIO = 0.9


def _signed_area_mm2(pts: list[Point2D]) -> float:
    n = len(pts)
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))


def _segments_intersect(a: Point2D, b: Point2D, c: Point2D, d: Point2D) -> bool:
    def cross(o: Point2D, p: Point2D, q: Point2D) -> float:
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    def on_seg(p: Point2D, q: Point2D, r: Point2D) -> bool:
        return (
            min(p[0], r[0]) - 1e-6 <= q[0] <= max(p[0], r[0]) + 1e-6
            and min(p[1], r[1]) - 1e-6 <= q[1] <= max(p[1], r[1]) + 1e-6
        )

    d1, d2 = cross(a, b, c), cross(a, b, d)
    d3, d4 = cross(c, d, a), cross(c, d, b)
    if ((d1 > 1e-6 and d2 < -1e-6) or (d1 < -1e-6 and d2 > 1e-6)) and (
        (d3 > 1e-6 and d4 < -1e-6) or (d3 < -1e-6 and d4 > 1e-6)
    ):
        return True
    if abs(d1) <= 1e-6 and on_seg(a, c, b):
        return True
    if abs(d2) <= 1e-6 and on_seg(a, d, b):
        return True
    if abs(d3) <= 1e-6 and on_seg(c, a, d):
        return True
    if abs(d4) <= 1e-6 and on_seg(c, b, d):
        return True
    return False


def _validate_profile(profile: list[Point2D], label: str = "extrude profile") -> list[Point2D]:
    pts = list(profile)
    if len(pts) >= 2 and abs(pts[-1][0] - pts[0][0]) <= 1e-6 and abs(pts[-1][1] - pts[0][1]) <= 1e-6:
        pts.pop()
    if len(pts) < 3:
        raise ValueError(f"{label} needs at least 3 distinct vertices")
    for x, z in pts:
        if abs(x) > 2000 or abs(z) > 2000:
            raise ValueError(f"{label} coordinate out of range")
    n = len(pts)
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        if abs(p[0] - q[0]) <= 1e-6 and abs(p[1] - q[1]) <= 1e-6:
            raise ValueError(f"{label} has duplicate adjacent vertices")
    if abs(_signed_area_mm2(pts)) < 1.0:
        raise ValueError(f"{label} area must be at least 1 mm^2")
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _segments_intersect(a, b, pts[j], pts[(j + 1) % n]):
                raise ValueError(f"{label} must not self-intersect")
    return pts


def _validate_sections(sections: "list[LoftSection]") -> None:
    """Normalize each profile in place. Vertex i of one section is joined to vertex i of the next."""
    for index, section in enumerate(sections):
        section.profile = _validate_profile(section.profile, f"loft section {index} profile")
    if len({len(section.profile) for section in sections}) != 1:
        raise ValueError("loft sections must all have the same number of vertices")
    if len({_signed_area_mm2(section.profile) > 0 for section in sections}) != 1:
        raise ValueError("loft sections must all list their vertices in the same direction")
    heights = [section.y_mm for section in sections]
    if any(low >= high for low, high in zip(heights, heights[1:])):
        raise ValueError("loft sections must have strictly increasing y_mm")
    # Blender stores coordinates in float32 metres. Distinct inputs can collapse on export.
    if len({struct.pack("f", y * 0.001) for y in heights}) != len(heights):
        raise ValueError("loft sections coincide at mesh precision")
    for section in sections:
        points = {struct.pack("ff", x * 0.001, z * 0.001) for x, z in section.profile}
        if len(points) != len(section.profile):
            raise ValueError("loft vertices coincide at mesh precision")
    for index, (low, high) in enumerate(zip(sections, sections[1:])):
        # An edge that turns around between two rings shrinks to a point on the way.
        for i, ((x, z), (u, v)) in enumerate(zip(low.profile, high.profile)):
            dx, dz = x - low.profile[i - 1][0], z - low.profile[i - 1][1]
            du, dv = u - high.profile[i - 1][0], v - high.profile[i - 1][1]
            dot = dx * du + dz * dv
            if dot < 0 and abs(dx * dv - dz * du) <= -dot * 1e-3:
                raise ValueError(f"loft side collapses between sections {index} and {index + 1}: "
                                 "start every profile at the matching vertex")
    if heights[-1] - heights[0] > MAX_LOFT_SPAN_MM:
        raise ValueError(f"loft sections must span at most {int(MAX_LOFT_SPAN_MM)} mm")


def _summarize_render_log(job: Path, fallback: str) -> str:
    return _summarize_render_log_file(job / "render.log", fallback)


def _summarize_render_log_file(log_path: Path, fallback: str) -> str:
    if not log_path.is_file():
        return fallback
    try:
        lines = [line.strip() for line in log_path.read_text(errors="replace").splitlines() if line.strip()]
    except OSError:
        return fallback
    if not lines:
        return fallback
    tail = lines[-15:]
    # Redact absolute filesystem paths before returning errors to callers
    cleaned = [re.sub(r"(?:/[\w.\-]+)+", "<path>", line) for line in tail]
    return "\n".join(cleaned)[-1200:]


class LoftSection(BaseModel):
    y_mm: FiniteFloat = Field(ge=-2000, le=2000)
    profile: list[Point2D] = Field(min_length=3, max_length=64)


class Shape(BaseModel):
    kind: Literal["box", "cylinder", "torus", "cone", "extrude", "loft", "marker"]
    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    center: Point
    size: Point = (1, 1, 1)
    rotation: Point = (0, 0, 0)
    repeat: int = Field(default=1, ge=1, le=256)
    step: Point = (0, 0, 0)
    pivot: Point = (0, 0, 0)
    angular_step: Point = (0, 0, 0)
    tube_mm: FiniteFloat | None = Field(default=None, gt=0, le=500)
    top_ratio: FiniteFloat | None = Field(default=None, ge=0, le=1)
    profile: list[Point2D] | None = Field(default=None, min_length=3, max_length=64)
    sections: list[LoftSection] | None = Field(default=None, min_length=2, max_length=32)
    operation: Literal["add", "subtract"] = "add"
    target: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,60}$")
    extras: dict[str, str | int | float | bool | list[int] | list[float]] = Field(default_factory=dict)
    bevel: FiniteFloat = Field(default=0, ge=0, le=10)
    color: str = Field(default="454951", pattern=r"^[a-fA-F0-9]{6}$")
    material: str = Field(default="SFF_Plastic_Matte_Black", pattern=r"^SFF_[A-Za-z0-9_]{1,50}$")
    metallic: FiniteFloat | None = Field(default=None, ge=0, le=1)
    roughness: FiniteFloat | None = Field(default=None, ge=0.02, le=1)
    opacity: FiniteFloat | None = Field(default=None, gt=0, le=1)
    emissive_strength: FiniteFloat | None = Field(default=None, ge=0, le=20)
    perf_pattern: Literal["hex", "round", "slot"] | None = None
    perf_pitch_mm: FiniteFloat | None = Field(default=None, ge=1.0, le=50.0)
    perf_open_ratio: FiniteFloat | None = Field(default=None, gt=0.05, lt=0.95)


class Design(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    category: AssetCategory
    mount_interface: str | None = Field(default=None, pattern=r"^[a-z0-9_.-]{3,60}$")
    chassis_layout: ChassisLayout | None = None
    finishes: list[CaseFinishSpec] | None = None
    fixed_parts: list[CaseFixedPartSpec] | None = None
    shapes: list[Shape] = Field(min_length=1, max_length=800)

    @field_validator("finishes", mode="before")
    @classmethod
    def _parse_finishes(cls, value):
        return None if value is None else normalize_case_finishes(value)

    @field_validator("fixed_parts", mode="before")
    @classmethod
    def _parse_fixed_parts(cls, value):
        return None if value is None else normalize_case_fixed_parts(value)

    @model_validator(mode="after")
    def check_shapes(self):
        if self.finishes is not None and self.category != "case":
            raise ValueError("finishes are only allowed for case designs")
        if self.fixed_parts is not None and self.category != "case":
            raise ValueError("fixed_parts are only allowed for case designs")
        if sum(s.repeat for s in self.shapes) > 800:
            raise ValueError("limited to 800 expanded shapes")

        vertices = sum(s.repeat * len(section.profile) for s in self.shapes for section in s.sections or ())
        if vertices > MAX_LOFT_VERTICES:
            raise ValueError(f"limited to {MAX_LOFT_VERTICES} expanded loft vertices")

        additive_counts: dict[str, int] = {}
        marker_names: set[str] = set()
        subtract_shapes = 0
        subtract_expanded = 0

        for s in self.shapes:
            for vec_name, vec in (("center", s.center), ("step", s.step), ("pivot", s.pivot)):
                if any(abs(v) > MAX_COORD_MM for v in vec):
                    raise ValueError(f"{vec_name} coordinate out of ±{int(MAX_COORD_MM)} mm range")
            if s.repeat > 1:
                for i in range(3):
                    if abs(s.center[i] + s.step[i] * (s.repeat - 1)) > MAX_COORD_MM:
                        raise ValueError("repeated shape extent exceeds ±5000 mm")
            for k in s.extras:
                if not (1 <= len(k) <= 63):
                    raise ValueError("extras key length must be 1..63 characters")
            if s.sections is not None and s.kind != "loft":
                raise ValueError("sections are only allowed on loft shapes")
            if s.perf_pattern is None:
                if s.perf_pitch_mm is not None or s.perf_open_ratio is not None:
                    raise ValueError("perf_pitch_mm and perf_open_ratio require perf_pattern")
            elif s.kind == "marker" or s.operation == "subtract":
                raise ValueError("perf_pattern is only allowed on additive mesh shapes")
            elif s.perf_pattern != "hex" and (s.perf_open_ratio or 0) > MAX_ROUNDED_OPEN_RATIO:
                raise ValueError(f"{s.perf_pattern} perf_open_ratio must be at most {MAX_ROUNDED_OPEN_RATIO}")

            if s.kind == "marker":
                if s.operation != "add":
                    raise ValueError("marker shape cannot use subtract operation")
                if s.repeat != 1:
                    raise ValueError("marker shape cannot use repeat > 1")
                if s.name in marker_names:
                    raise ValueError(f"duplicate marker name '{s.name}'")
                marker_names.add(s.name)
                continue

            if s.name == "mate_primary":
                raise ValueError("mate_primary is reserved for the datum marker")

            if s.kind == "extrude":
                if not s.profile:
                    raise ValueError("extrude shape requires profile polygon")
                s.profile = _validate_profile(s.profile)
                if s.size[1] <= 0 or s.size[1] > 2000:
                    raise ValueError("invalid extrude height")
            elif s.kind == "loft":
                if not s.sections:
                    raise ValueError("loft shape requires sections")
                _validate_sections(s.sections)
            else:
                if min(s.size) <= 0 or max(s.size) > 2000:
                    raise ValueError("invalid shape size")
                if s.kind == "torus" and s.tube_mm is not None:
                    if s.tube_mm >= min(s.size[0], s.size[2]) * 0.5:
                        raise ValueError("torus tube_mm must be smaller than half of its X/Z diameter")

            if s.operation == "add":
                additive_counts[s.name] = additive_counts.get(s.name, 0) + s.repeat
            else:
                subtract_shapes += 1
                subtract_expanded += s.repeat

        if not additive_counts:
            raise ValueError("design must include at least one mesh shape")
        if subtract_shapes > MAX_SUBTRACT_SHAPES or subtract_expanded > MAX_SUBTRACT_EXPANDED:
            raise ValueError(
                f"subtract shapes limited to {MAX_SUBTRACT_SHAPES} entries / {MAX_SUBTRACT_EXPANDED} expanded cutters"
            )

        total_boolean_ops = 0
        for s in self.shapes:
            if s.operation == "subtract":
                if not s.target or s.target not in additive_counts:
                    raise ValueError(f"subtract shape '{s.name}' target must reference an additive mesh shape")
                total_boolean_ops += additive_counts[s.target]
        if total_boolean_ops > MAX_BOOLEAN_OPS:
            raise ValueError(f"boolean operations (target instances × subtract shapes) limited to {MAX_BOOLEAN_OPS}")

        return self


class RenderQueueFull(Exception):
    """Too many renders are still waiting for the worker."""


class JobStorageUnavailable(Exception):
    """The jobs volume is full or cannot be written."""


def worker_alive(root: Path, max_age: float = 5.0) -> bool:
    try:
        return time.time() - (root / WORKER_HEARTBEAT).stat().st_mtime <= max_age
    except OSError:
        return False


def check_job_space(root: Path, min_free_bytes: int) -> None:
    try:
        root.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(root).free
    except OSError as exc:
        raise JobStorageUnavailable(type(exc).__name__) from exc
    if free < min_free_bytes:
        raise JobStorageUnavailable("not enough free space")


@contextmanager
def _queue_lock(root: Path):
    """Serializes admission between threads and API processes; released even if a process dies."""
    with (root / QUEUE_LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def count_unfinished(root: Path) -> int:
    return sum(1 for design in root.glob("*/design.json") if not (design.parent / "result.json").is_file())


def enqueue(root: Path, design: Design, *, meta: dict | None = None, max_unfinished: int | None = None,
            min_free_bytes: int = 0) -> Path:
    """Queue a render, or raise RenderQueueFull or JobStorageUnavailable without leaving a job behind."""
    check_job_space(root, min_free_bytes)
    try:
        with _queue_lock(root):
            if max_unfinished is not None and count_unfinished(root) >= max_unfinished:
                raise RenderQueueFull
            job = root / secrets.token_hex(12)
            job.mkdir()
            try:
                _atomic_write(job / "meta.json", json.dumps(meta or {}).encode())
                # The worker looks for this file, so it must come last.
                _atomic_write(job / "design.json", design.model_dump_json().encode())
            except BaseException:
                shutil.rmtree(job, ignore_errors=True)
                raise
            return job
    except OSError as exc:
        raise JobStorageUnavailable(type(exc).__name__) from exc


def wait_for_job(job: Path, timeout: float = 35.0) -> dict | None:
    result_file = job / "result.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result_file.is_file():
            return json.loads(result_file.read_text())
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    return json.loads(result_file.read_text()) if result_file.is_file() else None


def process(job: Path, executable: str = "blender", *, preview: bool = False) -> dict:
    script = Path(__file__).resolve().parent.parent.joinpath("render_glb_preview.py" if preview else "render_model.py")
    try:
        timeout: float = 180
        if preview:
            timeout = min(timeout, float((job / "preview.deadline").read_text()) - time.time())
            if timeout <= 0:
                raise TimeoutError("preview request expired")
        else:
            Design.model_validate_json((job / "design.json").read_bytes())
        with (job / "render.log").open("wb") as log:
            subprocess.run(
                [
                    executable,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(script),
                    "--",
                    str(job.resolve()),
                ],
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
        if not (job / "preview.webp").is_file() or (not preview and not (job / "model.glb").is_file()):
            raise RuntimeError("render output missing")
        result = {"status": "ready"}
    except subprocess.CalledProcessError:
        if job.is_dir():
            logging.warning("Render failed for %s (CalledProcessError)", job.name)
        result = {"status": "failed", "reason": _summarize_render_log(job, "blender render failed")}
    except Exception as exc:
        if job.is_dir():
            logging.warning("Render failed for %s (%s)", job.name, type(exc).__name__)
        result = {"status": "failed", "reason": str(exc) or type(exc).__name__}
    try:
        _atomic_write(job / "result.json", json.dumps(result).encode(), create_parent=not preview)
    except FileNotFoundError:
        if not preview:
            raise
    return result


def enqueue_convert(root: Path, data: bytes, ext: str, category: str, mount_interface: str = "") -> Path:
    """Queue a non-GLB modeling file for Blender conversion; the worker writes result.json."""
    ext = ext.lower()
    if ext not in CONVERT_EXTENSIONS:
        raise ValueError("unsupported modeling file")
    if mount_interface and not re.fullmatch(r"[a-z0-9_.-]{3,60}", mount_interface):
        raise ValueError("invalid mount interface")
    queue = root / CONVERT_QUEUE
    queue.mkdir(parents=True, exist_ok=True)
    job = queue / secrets.token_hex(12)
    job.mkdir()
    _atomic_write(job / f"input{ext}", data)
    spec = {"ext": ext, "category": category, "mount_interface": mount_interface}
    _atomic_write(job / "convert.json", json.dumps(spec).encode())
    return job


def wait_for_convert(job: Path, timeout: float = STUDIO_CONVERT_TIMEOUT_SEC) -> dict | None:
    return wait_for_job(job, timeout)


def process_convert(job: Path, executable: str = "blender", timeout: float = STUDIO_CONVERT_TIMEOUT_SEC) -> dict:
    job = job.resolve()
    script = Path(__file__).resolve().parent.parent / "convert_model.py"
    output = job / "model.glb"
    try:
        spec = json.loads((job / "convert.json").read_text())
        ext = spec["ext"]
        if ext not in CONVERT_EXTENSIONS:
            raise ValueError("unsupported modeling file")
        with (job / "convert.log").open("wb") as log:
            subprocess.run(
                [
                    executable,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(script),
                    "--",
                    str((job / f"input{ext}").resolve()),
                    str(output.resolve()),
                    str(spec.get("category") or ""),
                    str(spec.get("mount_interface") or ""),
                ],
                check=True,
                stdout=log,
                cwd=str(job),
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
        with output.open("rb") as stream:
            if stream.read(4) != b"glTF":
                raise RuntimeError("converted GLB missing")
        report_path = job / "convert-report.json"
        report = json.loads(report_path.read_text()) if report_path.is_file() else {}
        result = {"status": "ready", "report": report}
    except subprocess.CalledProcessError:
        result = {"status": "failed", "reason": _summarize_render_log_file(job / "convert.log", "blender conversion failed")}
    except Exception as exc:
        result = {"status": "failed", "reason": str(exc) or type(exc).__name__}
    try:
        _atomic_write(job / "result.json", json.dumps(result).encode(), create_parent=False)
    except FileNotFoundError:
        pass  # the API already gave up and removed the job
    return result


def _drain_converts(root: Path) -> None:
    for request in (root / CONVERT_QUEUE).glob("*/convert.json"):
        if not (request.parent / "result.json").is_file():
            process_convert(request.parent)
            break


def _drain_previews(root: Path) -> None:
    for request in (root / PREVIEW_QUEUE).glob("*/preview.deadline"):
        if not (request.parent / "result.json").is_file():
            process(request.parent, preview=True)


def run_worker(root: Path):
    root.mkdir(parents=True, exist_ok=True)

    for orphan in (root / CONVERT_QUEUE).glob("*"):
        if orphan.is_dir() and time.time() - orphan.stat().st_mtime > 600:
            shutil.rmtree(orphan, ignore_errors=True)

    def heartbeat():
        while True:
            (root / WORKER_HEARTBEAT).touch()
            time.sleep(1)

    threading.Thread(target=heartbeat, daemon=True).start()
    while True:
        _drain_previews(root)
        _drain_converts(root)
        designs = [path for path in root.glob("*/design.json") if not (path.parent / "result.json").is_file()]
        for request in sorted(designs, key=lambda path: path.stat().st_mtime):
            process(request.parent)
            break
        time.sleep(0.5)


if __name__ == "__main__":
    from ..config import get_settings

    run_worker(get_settings().STUDIO_JOBS_DIR)
