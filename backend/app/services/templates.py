from app.core.config import settings
from app.integrations.mediawiki import (
    get_template_data,
    list_mediawiki_template_names,
    strip_template_namespace,
)

# AI Extension에서 선택·생성을 허용하지 않는 틀 (위키에는 존재할 수 있음)
BLOCKED_TEMPLATE_NAMES = frozenset({"후기"})


def normalize_template_name(name: str) -> str:
    """틀 이름을 비교용으로 정규화합니다."""
    return strip_template_namespace((name or "").strip())


def is_template_allowed(name: str) -> bool:
    """해당 틀이 AI Extension에서 사용 가능한지 판별합니다."""
    normalized = normalize_template_name(name)
    if not normalized:
        return True
    blocked = {normalize_template_name(n).casefold() for n in BLOCKED_TEMPLATE_NAMES}
    return normalized.casefold() not in blocked


def blocked_template_message(name: str) -> str:
    """차단된 틀 사용 시 사용자에게 보여줄 오류 메시지를 반환합니다."""
    return f"'{normalize_template_name(name)}' 틀은 AI Extension에서 사용할 수 없습니다."


def validate_template_allowed(name: str) -> str | None:
    """차단된 틀이면 오류 메시지를, 허용이면 None을 반환합니다."""
    if not (name or "").strip():
        return None
    if not is_template_allowed(name):
        return blocked_template_message(name)
    return None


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
        if not is_template_allowed(name):
            continue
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
