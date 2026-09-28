#!/usr/bin/env python3
"""13개 부품 틀 TemplateData 존재 여부를 점검한다.

    cd backend && .venv/bin/python ../tools/audit_part_templatedata.py
"""

from __future__ import annotations

import json
import sys

import _common  # noqa: F401  backend 경로 등록

from app.integrations.mediawiki import get_templates_data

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
    templatedata = get_templates_data(PART_TEMPLATES)
    for name in PART_TEMPLATES:
        td = templatedata.get(name)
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
