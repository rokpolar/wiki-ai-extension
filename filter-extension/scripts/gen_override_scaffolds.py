#!/usr/bin/env python3
"""부품군별 overrides/*.json 스캐폴드를 생성한다.

실행 중인 filter_api(기본 127.0.0.1:49216)에서 각 부품군의 TemplateData 필드를
읽어, 필드명 휴리스틱으로 초기 widget/unit을 추정한 편집용 스캐폴드를 만든다.
이 추정값은 '출발점'일 뿐이며, 최종 표준화는 사람이 직접 파일을 고쳐서 한다.

사용법:
  python3 scripts/gen_override_scaffolds.py            # 없는 파일만 생성(기존 보존)
  python3 scripts/gen_override_scaffolds.py --force     # 전부 새로 생성(기존 덮어씀)
  python3 scripts/gen_override_scaffolds.py CPU Monitor # 특정 부품군만
  API=http://127.0.0.1:49216 python3 scripts/gen_override_scaffolds.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

API = os.environ.get("API", "http://127.0.0.1:49216").rstrip("/")
OVERRIDE_DIR = Path(__file__).resolve().parent.parent / "backend" / "overrides"

# 이미지/이름 파라미터는 패싯 대상이 아니므로 스캐폴드에서 제외
SKIP_PARAMS = {"이름", "사진", "대표사진", "대표 사진", "image", "photo", "name", "제목"}

# (필드명 키워드[소문자], widget, unit) — 위에서부터 먼저 매칭(구체적인 것 우선)
HEURISTICS: list[tuple[str, str, str]] = [
    ("가격", "range", "원"),
    ("출시일", "tags", ""),
    ("tdp", "range", "W"),
    ("소비 전력", "range", "W"), ("소비전력", "range", "W"),
    ("충전 전력", "range", "W"), ("정격 출력", "range", "W"),
    ("권장 파워", "range", "W"), ("출력", "range", "W"),
    ("동작 전압", "range", "V"), ("전압", "range", "V"),
    ("주사율", "range", "Hz"),
    ("응답 속도", "range", "ms"), ("응답속도", "range", "ms"),
    ("동작 클럭", "range", "MHz"), ("기본클럭", "range", "GHz"),
    ("최대클럭", "range", "GHz"), ("클럭", "range", "MHz"),
    ("배터리", "range", "Wh"),
    ("메모리 규격", "tags", ""), ("메모리 호환", "tags", ""),
    ("메모리 용량", "range", "GB"), ("메모리 버스", "range", "bit"),
    ("메모리", "range", "GB"),
    ("l3캐시", "range", "MB"), ("캐시", "range", "MB"),
    ("용량", "range", "GB"),
    ("화면 크기", "range", "인치"), ("디스플레이", "range", "인치"),
    ("라디에이터", "range", "mm"), ("팬 크기", "range", "mm"),
    ("높이", "range", "mm"),
    ("사이즈", "dimensions", "mm"), ("크기", "dimensions", "mm"),
    ("부피", "range", "L"),
    ("무게", "range", "g"),
    ("소음", "range", "dB"),
    ("최대풍량", "range", "CFM"), ("풍량", "range", "CFM"),
    ("최대풍압", "range", "mmH2O"), ("풍압", "range", "mmH2O"),
    ("팬속", "range", "RPM"), ("팬 속도", "range", "RPM"), ("팬속도", "range", "RPM"),
    ("밝기", "range", "nit"),
    ("명암비", "tags", ""),
    ("코어", "range", "개"),
    ("공정", "range", "nm"),
    ("전원부", "range", "페이즈"),
    ("m.2", "range", "개"),
    ("pcie", "range", "개"),
    ("내구성", "range", "TBW"),
    ("보증기간", "range", "년"), ("보증", "range", "년"),
    ("읽기/쓰기", "range", "MB/s"), ("속도", "range", ""),
    # 이하 분류형(tags)
    ("해상도", "tags", ""), ("제조사", "tags", ""), ("브랜드", "tags", ""),
    ("칩셋제조사", "tags", ""), ("칩셋명", "tags", ""), ("칩셋", "tags", ""),
    ("소켓", "tags", ""), ("폼팩터", "tags", ""), ("규격", "tags", ""),
    ("방식", "tags", ""), ("종류", "tags", ""), ("지원", "tags", ""),
    ("인터페이스", "tags", ""), ("프로토콜", "tags", ""), ("패널", "tags", ""),
    ("화면 비율", "tags", ""), ("비율", "tags", ""), ("단자", "tags", ""),
    ("커넥터", "tags", ""), ("베어링", "tags", ""), ("운영체제", "tags", ""),
    ("프로세서", "tags", ""), ("그래픽", "tags", ""), ("저장장치", "tags", ""),
    ("램 타이밍", "tags", ""), ("오버클럭", "tags", ""), ("방열판", "tags", ""),
    ("led", "tags", ""), ("내장그래픽", "tags", ""), ("핀", "tags", ""),
    ("색상 영역", "tags", ""), ("스탠드", "tags", ""), ("vesa", "tags", ""),
    ("터치", "tags", ""), ("연결", "tags", ""), ("여부", "tags", ""),
    ("컨트롤러", "tags", ""), ("ddr", "tags", ""), ("냉각", "tags", ""),
    ("재질", "tags", ""), ("수냉", "tags", ""), ("호환", "tags", ""),
]


def guess(field: str) -> tuple[str, str]:
    low = field.lower()
    for kw, widget, unit in HEURISTICS:
        if kw in low:
            return widget, unit
    return "tags", ""  # 기본은 분류형


def http_json(path: str) -> dict:
    with urllib.request.urlopen(f"{API}{path}", timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_scaffold(name: str, label: str) -> dict:
    group = http_json("/api/group/" + urllib.parse.quote(name))
    td_fields = group.get("fields", {}) or {}
    facet_widget = {f["field"]: f["widget"] for f in group.get("facets", [])}

    fields: dict[str, dict] = {}
    for param in td_fields:
        if param in SKIP_PARAMS:
            continue
        widget, unit = guess(param)
        # 실데이터 패싯이 분류형으로 잡혔으면(=실제 값이 텍스트) tags를 우선 신뢰
        if facet_widget.get(param) == "tags":
            widget = "tags"
        entry: dict = {"widget": widget}
        if unit:
            entry["unit"] = unit
        if widget == "tags":
            entry["multi"] = False
        fields[param] = entry

    return {
        "label": label or name,
        "fields": fields,
        "card_tags": [],
        "card_metric": None,
        "spec_bars": [],
        "sort_default": None,
    }


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv

    groups = {g["name"]: g.get("label") or g["name"] for g in http_json("/api/templates")["groups"]}
    targets = args or list(groups.keys())

    OVERRIDE_DIR.mkdir(parents=True, exist_ok=True)
    for name in targets:
        if name not in groups:
            print(f"skip (부품군 아님): {name}")
            continue
        path = OVERRIDE_DIR / f"{name}.json"
        if path.exists() and not force:
            print(f"keep (이미 존재): {path.name}")
            continue
        scaffold = build_scaffold(name, groups[name])
        path.write_text(json.dumps(scaffold, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path.name} ({len(scaffold['fields'])} fields)")


if __name__ == "__main__":
    main()
