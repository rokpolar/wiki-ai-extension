from mediawiki_client import get_template_data, list_mediawiki_template_names
from config import settings


def _split_params_by_required(td: dict) -> tuple[list[str], list[str]]:
    """TemplateData에서 필수·선택 파라미터 이름 목록을 분리합니다."""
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
    """미디어위키 틀 목록과 TemplateData 메타를 반환합니다."""
    if settings.is_mediawiki_mock:
        return []

    try:
        wiki_names = list_mediawiki_template_names()
    except Exception as exc:
        print(f"WARNING: MediaWiki 틀 목록 조회 실패: {exc}")
        return []

    result: list[dict] = []
    for name in wiki_names:
        td = None
        try:
            td = get_template_data(name)
        except Exception as exc:
            print(f"WARNING: TemplateData 조회 실패 ({name}): {exc}")

        if td and td.get("params"):
            required, optional = _split_params_by_required(td)
            description = td.get("description") or ""
            has_template_data = True
        else:
            required, optional = [], []
            description = (td or {}).get("description") or ""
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

    return sorted(result, key=lambda x: x["name"].casefold())
