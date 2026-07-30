#!/usr/bin/env python3
"""13개 부품 틀 TemplateData 존재 여부를 점검한다."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from mediawiki_client import get_template_data

PART_TEMPLATES = [
    "Case",
    "CPU",
    "CPU쿨러",
    "DRAM",
    "Fan",
    "GPU",
    "Laptop",
    "MiniPC",
    "Monitor",
    "Motherboard",
    "PSU",
    "SSD",
    "TabletPC",
]


def main() -> int:
    report: dict[str, dict] = {}
    missing: list[str] = []
    for name in PART_TEMPLATES:
        td = get_template_data(name)
        params = (td or {}).get("params") or {}
        required = [k for k, v in params.items() if v.get("required")]
        report[name] = {
            "has_template_data": bool(params),
            "param_count": len(params),
            "required_count": len(required),
            "required_fields": required[:20],
        }
        if not params:
            missing.append(name)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if missing:
        print(f"\nMISSING TemplateData: {', '.join(missing)}", file=sys.stderr)
        return 1
    print("\nOK — all 13 part templates have TemplateData params.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
