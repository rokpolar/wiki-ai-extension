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

    parts = [f"틀 '{template_name}' 필드 가이드:"]
    if required:
        parts.append(f"- 필수 fields 키: {', '.join(required)}")
    if optional:
        parts.append(f"- 선택 fields 키: {', '.join(optional)}")
    if not required and not optional:
        parts.append("- 원본 내용에서 틀에 적합한 key-value를 자유롭게 추출하세요.")
    return "\n".join(parts)
