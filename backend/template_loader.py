import json
from pathlib import Path

_SCHEMAS_PATH = Path(__file__).parent / "templates" / "schemas.json"
_cached_schemas: dict | None = None


def load_schemas() -> dict:
    global _cached_schemas
    if _cached_schemas is None:
        with open(_SCHEMAS_PATH, encoding="utf-8") as f:
            _cached_schemas = json.load(f)
    return _cached_schemas


def get_template_schema(template_name: str) -> dict:
    schemas = load_schemas()
    return schemas.get(template_name, schemas["default"])


def list_templates() -> list[dict]:
    schemas = load_schemas()
    return [
        {"name": name, **schema}
        for name, schema in schemas.items()
        if name != "default"
    ]


def build_schema_prompt_section(template_name: str) -> str:
    schema = get_template_schema(template_name)
    required = schema.get("required", [])
    optional = schema.get("optional", [])

    parts = [f"틀 '{template_name}' 필드 가이드 (로컬 스키마):"]
    if required:
        parts.append(f"- 필수 fields 키: {', '.join(required)}")
    if optional:
        parts.append(f"- 선택 fields 키: {', '.join(optional)}")
    if not required and not optional:
        parts.append("- 원본 내용에서 틀에 적합한 key-value를 자유롭게 추출하세요.")
    return "\n".join(parts)


def build_templatedata_prompt_section(template_name: str, td: dict) -> str:
    """미디어위키 TemplateData에서 추출한 파라미터 정의로 프롬프트 섹션을 구성합니다."""
    parts = [f"틀 '{template_name}' 필드 가이드 (MediaWiki TemplateData):"]
    if td.get("description"):
        parts.append(f"- 틀 설명: {td['description']}")

    params = td.get("params", {}) or {}
    order = td.get("param_order") or list(params.keys())

    required_lines: list[str] = []
    suggested_lines: list[str] = []
    optional_lines: list[str] = []
    for name in order:
        p = params.get(name, {})
        line = f"  - `{name}`"
        if p.get("label"):
            line += f" ({p['label']})"
        type_str = p.get("type") or "unknown"
        line += f" [type={type_str}]"
        if p.get("description"):
            line += f" — {p['description']}"
        if p.get("aliases"):
            line += f" (별칭: {', '.join(p['aliases'])})"
        if p.get("default"):
            line += f" (기본값: {p['default']})"
        if p.get("required"):
            required_lines.append(line)
        elif p.get("suggested"):
            suggested_lines.append(line)
        else:
            optional_lines.append(line)

    if required_lines:
        parts.append("- 필수 파라미터:")
        parts.extend(required_lines)
    if suggested_lines:
        parts.append("- 권장 파라미터:")
        parts.extend(suggested_lines)
    if optional_lines:
        parts.append("- 선택 파라미터:")
        parts.extend(optional_lines)

    parts.append(
        "응답의 'fields' 딕셔너리 key는 위 파라미터 이름(또는 별칭)과 정확히 일치해야 합니다. "
        "정보가 부족한 파라미터는 생략하거나 빈 문자열로 두세요. 추측해서 새로운 키를 만들지 마세요."
    )
    return "\n".join(parts)


def build_field_prompt_section(template_name: str, templatedata: dict | None = None) -> str:
    """TemplateData가 있으면 그것을, 없으면 로컬 스키마를 사용합니다."""
    if templatedata and templatedata.get("params"):
        return build_templatedata_prompt_section(template_name, templatedata)
    return build_schema_prompt_section(template_name)
