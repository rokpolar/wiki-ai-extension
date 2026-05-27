from template_loader import get_template_schema, list_templates as list_local_templates
from mediawiki_client import get_template_data, list_mediawiki_template_names
from config import settings


def _split_params_by_required(td: dict) -> tuple[list[str], list[str]]:
    required, optional = [], []
    params = td.get("params", {}) or {}
    order = td.get("param_order") or list(params.keys())
    for name in order:
        p = params.get(name, {})
        if p.get("required"):
            required.append(name)
        else:
            optional.append(name)
    return required, optional


def list_templates_for_ui() -> list[dict]:
    """미디어위키 틀 목록을 우선하고 TemplateData → 로컬 스키마 순으로 메타를 병합합니다."""
    local_by_name = {t["name"]: t for t in list_local_templates()}
    result: list[dict] = []
    seen: set[str] = set()

    wiki_names: list[str] = []
    if not settings.is_mediawiki_mock:
        try:
            wiki_names = list_mediawiki_template_names()
        except Exception as exc:
            print(f"WARNING: MediaWiki 틀 목록 조회 실패, 로컬 스키마만 사용: {exc}")

    for name in wiki_names:
        seen.add(name)
        local_meta = local_by_name.get(name, {})
        local_schema = get_template_schema(name) if name in local_by_name else {}

        td = None
        try:
            td = get_template_data(name)
        except Exception as exc:
            print(f"WARNING: TemplateData 조회 실패 ({name}): {exc}")

        if td and td.get("params"):
            required, optional = _split_params_by_required(td)
            description = td.get("description") or local_meta.get("description") or local_schema.get("description", "")
            has_template_data = True
        else:
            required = local_meta.get("required") or local_schema.get("required", [])
            optional = local_meta.get("optional") or local_schema.get("optional", [])
            description = local_meta.get("description") or local_schema.get("description", "")
            has_template_data = False

        result.append(
            {
                "name": name,
                "description": description,
                "required": required,
                "optional": optional,
                "source": "wiki",
                "has_template_data": has_template_data,
            }
        )

    if not wiki_names:
        for item in list_local_templates():
            result.append({**item, "source": "local", "has_template_data": False})
        return sorted(result, key=lambda x: x["name"].casefold())

    for name, meta in local_by_name.items():
        if name not in seen:
            result.append({**meta, "name": name, "source": "local", "has_template_data": False})

    return sorted(result, key=lambda x: x["name"].casefold())
