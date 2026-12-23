"""Inspect existing infobox migration without Wiki writes. Classify each field as empty, parsed
(deterministic number/unit/dimensions with a proposal), composite (values/conditions/notes
requiring manual separation), not_filename (URL or file syntax in a photo field),
unknown_param (no schema mapping), or text (short text that can be copied).
"""

from __future__ import annotations

import re

import mwparserfromhell

from app.integrations.mediawiki.fileinfo import normalize_file_name
from app.products.infobox import template_params
from app.products.schema import CATEGORIES

_NUMBER_UNIT = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(mm|L|W|MHz|GB|RPM|CFM|dBA|bit)\s*$", re.IGNORECASE
)
_DIMENSIONS = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*(?:[x×*]\s*(\d+(?:\.\d+)?))?\s*(mm)?\s*$",
    re.IGNORECASE,
)
_COMPOSITE = re.compile(r"(;|/|\n|<br\s*/?>|\(|\)|최대|최소|약|이하|이상|\d.*,.*\d)")
_NOTE = re.compile(r"(확인|미상|불명|추정|TODO|\?)")


def _params_by_template(template: str) -> tuple[str | None, set[str]]:
    for category, schema in CATEGORIES.items():
        if schema["template"].casefold() == template.casefold():
            return category, set(template_params(category))
    return None, set()


def classify(param: str, value: str) -> dict:
    text = value.strip()
    if not text:
        return {"param": param, "status": "empty"}
    if param == "사진":
        name = normalize_file_name(text)
        if not name:
            return {"param": param, "status": "not_filename", "value": text[:120]}
        return {"param": param, "status": "parsed", "proposed": {"filename": name}}
    if _NOTE.search(text):
        return {
            "param": param,
            "status": "composite",
            "value": text[:120],
            "reason": "메모, 추정 표현",
        }
    if match := _NUMBER_UNIT.match(text):
        return {
            "param": param,
            "status": "parsed",
            "proposed": {
                "kind": "quantity",
                "value": float(match.group(1)),
                "unit": match.group(2),
            },
        }
    if match := _DIMENSIONS.match(text):
        axes = [float(x) for x in match.groups()[:3] if x]
        return {
            "param": param,
            "status": "parsed",
            "proposed": {"kind": "dimensions", "values": axes, "unit": "mm", "axes": "확인 필요"},
        }
    if _COMPOSITE.search(text) or len(text) > 60:
        return {
            "param": param,
            "status": "composite",
            "value": text[:120],
            "reason": "여러 값, 조건이 한 칸에 있음",
        }
    return {"param": param, "status": "text", "value": text}


def dry_run(page_title: str, wikitext: str, revision_id: int | None) -> dict:
    code = mwparserfromhell.parse(wikitext or "")
    for template in code.filter_templates(recursive=False):
        name = re.sub(r"^(틀|template)\s*:\s*", "", str(template.name).strip(), flags=re.IGNORECASE)
        category, known = _params_by_template(name)
        if category is None:
            continue
        rows = []
        for param in template.params:
            key = str(param.name).strip()
            row = classify(key, str(param.value))
            if key not in known:
                row = {**row, "status": "unknown_param"}
            rows.append(row)
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        return {
            "page_title": page_title,
            "revision_id": revision_id,
            "template": name,
            "category": category,
            "params": rows,
            "counts": counts,
            "writes": "none",
        }
    return {
        "page_title": page_title,
        "revision_id": revision_id,
        "template": None,
        "category": None,
        "params": [],
        "counts": {},
        "writes": "none",
    }


def templatedata_proposal(category: str) -> dict:
    """Propose TemplateData descriptions, types and examples without changing parameter names."""
    from app.products.format_contract import suggested_values, templatedata_type

    schema = CATEGORIES[category]
    fixed_examples = {
        "dimensions": "135 × 335 × 220 mm (W×D×H)",
        "date": "2024년 5월",
        "price": "1,590,000 KRW (KR, 2024년 1월, 출시가)",
        "warranty": "3년 (KR)",
        "bool": "예",
    }

    def example(spec: dict) -> str:
        if spec["kind"] in ("quantity", "integer"):
            return f"<숫자> {spec.get('unit') or ''}".strip()
        if spec["kind"] == "enum":
            return ", ".join(spec.get("labels", {}).get(c, c) for c in spec["choices"][:3])
        return fixed_examples.get(spec["kind"], "")

    params: dict[str, dict] = {
        "이름": {
            "label": "이름",
            "type": "line",
            "description": "제조사와 전체 모델명. 하드웨어 버전은 이름에 붙이지 않고 버전 칸에 쓴다.",
        },
        "사진": {
            "label": "사진",
            "type": "wiki-file-name",
            "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다.",
        },
    }
    if "사진" not in schema["infobox"]:
        params.pop("사진")
    for name, spec in schema["fields"].items():
        param = spec.get("param")
        if not param or param in params:
            continue
        description = f"{name} ({spec['kind']}"
        if spec.get("unit"):
            description += f", 단위 {spec['unit']}"
        description += "). 출처에 있는 값만, 조건, 허용 오차는 괄호로 남긴다."
        entry = {
            "label": param,
            "type": templatedata_type(spec),
            "description": description,
            "example": example(spec),
        }
        choices = suggested_values(spec)
        if choices:
            entry["suggestedvalues"] = choices
        params[param] = entry
    if "제조사" in template_params(category):
        params.setdefault("제조사", {"label": "제조사", "type": "line"})
    for spec in schema.get("configurations", {}).values():
        param = spec.get("param")
        if param and param not in params:
            params[param] = {
                "label": param,
                "type": "line",
                "description": "구성별 조건과 수치를 함께 표시합니다. 수치 비교에는 정규화 사양의 같은 configuration을 사용합니다.",
            }
    if category == "ram":
        params["용량"].update(
            type="line",
            description="제품군의 용량을 /로 구분하고 GB는 끝에 한 번 표시합니다. 키트는 전체 용량 기준이며, SKU별 조합은 SKU 사양에 함께 기록합니다.",
            example="16 / 32 GB",
        )
        params["동작 클럭"].update(
            type="line",
            description="지원 전송률을 /로 구분하고 MT/s는 끝에 한 번 표시합니다. MHz로 임의 변환하지 않습니다.",
            example="4800 / 5600 / 6000 MT/s",
        )
        params["SKU 사양"] = {
            "label": "SKU별 사양",
            "type": "line",
            "description": "선택 항목. SKU별 capacity_gb(키트 전체 GB), speed_mts(MT/s 숫자 배열), timings, voltage_v를 함께 저장하는 JSON 배열. 독립된 목록의 순서로 조합을 추측하지 않습니다.",
            "example": '[{"sku":"MODEL-16-6000","capacity_gb":16,"speed_mts":[6000],"timings":"CL30"},{"sku":"MODEL-32-5600","capacity_gb":32,"speed_mts":[5600],"timings":"CL36"}]',
        }
    if category == "hdd":
        params["용량"].update(
            description="출처의 용량을 그대로 적습니다. 1000 GB 이상은 TB로 표시되며(1 TB = 1000 GB), 저장 값은 GB입니다.",
            example="24 TB",
        )
    if category == "ssd":
        params["용량"].update(
            type="line",
            description="한 용량이면 그 값, 여러 용량으로 팔리는 제품군이면 /로 구분하고 GB는 끝에 한 번 표시합니다. 용량별 사양은 SKU 사양에 함께 기록합니다.",
            example="1000 / 2000 / 4000 GB",
        )
        params["내구성"].update(
            type="line",
            description="용량별로 다르면 /로 구분하고 TBW는 끝에 한 번 표시합니다.",
            example="600 / 1200 / 2400 TBW",
        )
        params["SKU 사양"] = {
            "label": "SKU별 사양",
            "type": "line",
            "description": "선택 항목. 여러 용량(또는 방열판 유무)으로 팔리는 제품군의 SKU마다 capacity_gb, read_mbs, write_mbs, endurance_tbw, heatsink(true/false), price_amount, price_currency, price_region, price_as_of를 함께 저장하는 JSON 배열. 용량, 속도, 내구성 칸은 이 행들로 생성됩니다.",
            "example": '[{"sku":"MODEL-1TB","capacity_gb":1000,"read_mbs":7000,"write_mbs":6000,"endurance_tbw":600,"heatsink":false,"price_amount":99.99,"price_currency":"USD"}]',
        }
    params["버전"] = {
        "label": "버전",
        "type": "line",
        "description": "같은 모델의 하드웨어 버전이 둘 이상일 때 그 버전 이름. 버전마다 이 틀을 하나씩 쓰고 이름과 제조사는 같게 둡니다. 정규화 사양은 첫 인포박스에만 둡니다.",
        "example": "Rev. B",
    }
    params["정규화 사양"] = {
        "label": "정규화 사양",
        "type": "string",
        "description": "생성된 nowiki JSON v1. 축, 단위, 구성별 조건, 통화를 보존합니다. 표시 사양을 수정하면 해시가 만료되므로 함께 다시 생성합니다. 임의로 숫자를 추정하지 않습니다.",
    }
    params["문서 상태"] = {
        "label": "문서 상태",
        "type": "string",
        "default": "production",
        "description": "production 또는 test. 시험 문서는 공개 제품 검색/필터에서 제외합니다.",
    }
    for name in template_params(category):
        params.setdefault(
            name,
            {
                "label": name,
                "type": "line",
                "description": "기존 표시 칸이다. 복합 값의 조건은 유지하고 최댓값으로 합치지 않는다.",
            },
        )
    order = template_params(category)
    return {
        "description": f"{schema['template']} 제품 정보 표준 인포박스",
        "template": schema["template"],
        "format": "block",
        "paramOrder": order,
        "params": params,
        "apply": "manual_approval_required",
    }
