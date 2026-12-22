"""Fail closed before writing any public object, including admin and queued approvals."""
import os
from pathlib import Path
import subprocess

from ..domain.glb_validator import GlbParseError, validate_glb_bytes

RUNNER = Path(__file__).resolve().parents[3] / "dist/motion/check.mjs"


def check_case_publication(data: bytes, part_id: str | None) -> str | None:
    try:
        result = validate_glb_bytes(data, "case")
    except GlbParseError:
        return "잘못된 케이스 GLB"
    failures = [check.detail for check in result.checks if check.severity == "fail"]
    if failures:
        return "케이스 승인 불가 · " + " / ".join(failures)
    try:
        run = subprocess.run(
            ["node", "--max-old-space-size=256", str(RUNNER), part_id or "community"],
            input=data, timeout=15, env={"PATH": os.environ.get("PATH", "")}, capture_output=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "케이스 동작 검사를 실행하지 못했습니다"
    if run.returncode or not run.stdout.startswith(b"PASS "):
        return "케이스 양측 패널 열기·닫기 또는 분해·복귀 검사 실패"
    return None
