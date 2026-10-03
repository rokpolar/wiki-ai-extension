"""기존 문서 인포박스를 구조화 스키마로 옮길 수 있는지 보는 dry-run. 위키를 고치지 않는다.

각 칸을 다음 중 하나로 분류한다.
- empty: 비어 있음
- parsed: 숫자·단위·치수처럼 규칙으로 바로 읽힘 (제안 값 포함)
- composite: 여러 값, 조건, 메모가 한 칸에 섞여 있음 → 사람이 나눠야 함
- not_filename: 사진 칸에 URL이나 파일 문법
- unknown_param: 스키마에 대응하는 칸이 없음
- text: 그대로 옮길 수 있는 짧은 글
"""

from __future__ import annotations

import re

import mwparserfromhell

from app.integrations.mediawiki.fileinfo import normalize_file_name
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
            params = {"이름", "사진", "제조사"}
            params.update(spec["param"] for spec in schema["fields"].values() if spec.get("param"))
            params.update(
                spec["param"]
                for spec in schema.get("configurations", {}).values()
                if spec.get("param")
            )
            return category, params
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
            "reason": "메모·추정 표현",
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
            "reason": "여러 값·조건이 한 칸에 있음",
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
    """TemplateData 개선안. 기존 칸 이름은 그대로 두고 설명·자료형·예시만 채운다."""
    schema = CATEGORIES[category]
    types = {"quantity": "string", "integer": "number", "date": "date", "bool": "boolean"}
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
            "type": "string",
            "description": "제조사, 모델, 리비전을 포함한 제품명",
        },
        "사진": {
            "label": "사진",
            "type": "wiki-file-name",
            "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다.",
        },
    }
    for name, spec in schema["fields"].items():
        param = spec.get("param")
        if not param or param in params:
            continue
        description = f"{name} ({spec['kind']}"
        if spec.get("unit"):
            description += f", 단위 {spec['unit']}"
        description += "). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다."
        params[param] = {
            "label": param,
            "type": types.get(spec["kind"], "string"),
            "description": description,
            "example": example(spec),
        }
    return {"template": schema["template"], "params": params, "apply": "manual_approval_required"}
