"""틀 목록·사용 정책 — AI Extension에서 고를 수 있는 틀과 차단된 틀."""

from __future__ import annotations

import json

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.integrations.mediawiki import (
    get_templates_data,
    list_template_names,
    strip_template_namespace,
)

# AI Extension에서 선택·생성을 허용하지 않는 틀 (위키에는 존재할 수 있음)
BLOCKED_TEMPLATE_NAMES = frozenset({"후기"})
_BLOCKED_KEYS = frozenset(name.casefold() for name in BLOCKED_TEMPLATE_NAMES)


def normalize_template_name(name: str) -> str:
    return strip_template_namespace((name or "").strip())


def is_template_allowed(name: str) -> bool:
    normalized = normalize_template_name(name)
    return not normalized or normalized.casefold() not in _BLOCKED_KEYS


def blocked_template_message(name: str) -> str:
    return f"'{normalize_template_name(name)}' 틀은 AI Extension에서 사용할 수 없습니다."


def validate_template_allowed(name: str | None) -> str | None:
    """차단된 틀이면 오류 메시지, 허용이면 None."""
    if not (name or "").strip() or is_template_allowed(name):
        return None
    return blocked_template_message(name)


def _split_params_by_required(td: dict) -> tuple[list[str], list[str]]:
    params = td.get("params") or {}
    order = td.get("param_order") or list(params)
    required = [n for n in order if (params.get(n) or {}).get("required")]
    return required, [n for n in order if n not in required]


def _template_info(name: str, td: dict | None) -> dict:
    has_params = bool(td and td.get("params"))
    required, optional = _split_params_by_required(td) if has_params else ([], [])
    return {
        "name": name,
        "description": (td or {}).get("description") or "",
        "required": required,
        "optional": optional,
        "source": "wiki",
        "has_template_data": has_params,
    }


def list_templates_for_ui() -> list[dict]:
    """위키의 틀 목록과 TemplateData 요약 (차단된 틀 제외, 이름순). 결과는 잠시 캐시한다."""
    client = get_redis()
    ttl = settings.TEMPLATEDATA_CACHE_SEC
    if ttl and (cached := client.get(keys.TEMPLATE_LIST_CACHE)):
        return json.loads(cached)

    names = [name for name in list_template_names() if is_template_allowed(name)]
    templatedata = get_templates_data(names)
    result = sorted(
        (_template_info(name, templatedata.get(name)) for name in names),
        key=lambda item: item["name"].casefold(),
    )
    if ttl:
        client.setex(keys.TEMPLATE_LIST_CACHE, ttl, json.dumps(result, ensure_ascii=False))
    return result
