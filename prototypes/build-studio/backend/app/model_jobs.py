"""Minimal file queue for offline Blender rendering."""
import json
import logging
import secrets
import subprocess
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from .models import AssetCategory
from .submissions import _atomic_write

Point = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Shape(BaseModel):
    kind: Literal["box", "cylinder", "torus", "marker"]
    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    center: Point
    size: Point = (1, 1, 1)
    rotation: Point = (0, 0, 0)
    repeat: int = Field(default=1, ge=1, le=256)
    step: Point = (0, 0, 0)
    pivot: Point = (0, 0, 0)
    angular_step: Point = (0, 0, 0)
    tube_mm: FiniteFloat | None = Field(default=None, gt=0, le=500)
    extras: dict[str, str | int | list[int]] = Field(default_factory=dict)
    bevel: FiniteFloat = Field(default=0, ge=0, le=10)
    color: str = Field(default="454951", pattern=r"^[a-fA-F0-9]{6}$")
    material: str = Field(default="SFF_Plastic_Matte_Black", pattern=r"^SFF_[A-Za-z0-9_]{1,50}$")


class Design(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    category: AssetCategory
    mount_interface: str | None = Field(default=None, pattern=r"^[a-z0-9_.-]{3,60}$")
    shapes: list[Shape] = Field(min_length=1, max_length=800)

    @model_validator(mode="after")
    def check_shapes(self):
        if sum(s.repeat for s in self.shapes) > 800:
            raise ValueError("limited to 800 expanded shapes")
        if all(s.kind == "marker" for s in self.shapes):
            raise ValueError("design must include at least one mesh shape")
        for s in self.shapes:
            if s.kind != "marker" and (min(s.size) <= 0 or max(s.size) > 2000):
                raise ValueError("invalid shape size")
        return self


def enqueue(root: Path, design: Design) -> Path:
    job = root / secrets.token_hex(12)
    job.mkdir(parents=True)
    _atomic_write(job / "design.json", design.model_dump_json().encode())
    return job


def wait_for_job(job: Path, timeout: float = 35.0) -> dict | None:
    result_file = job / "result.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result_file.is_file():
            return json.loads(result_file.read_text())
        time.sleep(0.25)
    return json.loads(result_file.read_text()) if result_file.is_file() else None


def process(job: Path, executable: str = "blender") -> dict:
    script = Path(__file__).with_name("render_model.py")
    try:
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
                timeout=180,
            )
        if not (job / "model.glb").is_file() or not (job / "preview.webp").is_file():
            raise RuntimeError("render output missing")
        result = {"status": "ready"}
    except Exception as exc:
        logging.exception("Render failed for %s", job.name)
        result = {"status": "failed", "reason": str(exc) or type(exc).__name__}
    _atomic_write(job / "result.json", json.dumps(result).encode())
    return result


if __name__ == "__main__":
    from .config import get_settings

    root = get_settings().STUDIO_JOBS_DIR
    root.mkdir(parents=True, exist_ok=True)
    while True:
        pending = [f for f in root.glob("*/design.json") if not (f.parent / "result.json").exists()]
        for design_file in sorted(pending, key=lambda p: p.stat().st_mtime):
            process(design_file.parent)
        time.sleep(0.5)
