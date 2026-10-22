"""부품군별 override 설정(JSON)을 로드한다. 파일이 없으면 None(순수 자동)."""

from __future__ import annotations

import json
from pathlib import Path

_OVERRIDE_DIR = Path(__file__).resolve().parent / "overrides"


def load_override(template_name: str) -> dict | None:
    """overrides/{template}.json 을 읽는다. 없으면 None."""
    path = _OVERRIDE_DIR / f"{template_name}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # 깨진 설정은 무시(자동 모드로 폴백)
        print(f"WARNING: override 로드 실패 ({template_name}): {exc}")
        return None
