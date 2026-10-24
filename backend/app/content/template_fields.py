def build_templatedata_prompt_section(template_name: str, td: dict) -> str:
    """미디어위키 TemplateData에서 추출한 파라미터 정의로 프롬프트 섹션을 구성합니다.

    약한(30B급) 모델도 스캔하기 쉽도록 필수/권장/선택을 분리한 짧은 목록으로 만든다.
    """
    parts = [f"'{template_name}' 틀 필드 안내 (MediaWiki TemplateData 기준):"]
    if td.get("description"):
        parts.append(f"틀 설명: {td['description']}")

    params = td.get("params", {}) or {}
    order = td.get("param_order") or list(params.keys())

    def _line(name: str) -> str:
        p = params.get(name, {})
        label = p.get("label")
        head = f"  - `{name}`" + (f" ({label})" if label else "")
        desc = p.get("description")
        if desc:
            head += f": {desc}"
        aliases = p.get("aliases")
        if aliases:
            head += f" [별칭: {', '.join(aliases)}]"
        return head

    required = [n for n in order if params.get(n, {}).get("required")]
    suggested = [
        n
        for n in order
        if params.get(n, {}).get("suggested") and not params.get(n, {}).get("required")
    ]
    optional = [n for n in order if n not in required and n not in suggested]

    if required:
        parts.append("필수 항목:")
        parts.extend(_line(n) for n in required)
    if suggested:
        parts.append("권장 항목:")
        parts.extend(_line(n) for n in suggested)
    if optional:
        parts.append("선택 항목:")
        parts.extend(_line(n) for n in optional)

    parts.append(
        "fields의 key는 위 이름(또는 별칭)과 정확히 같아야 한다. "
        "목록에 없는 key는 만들지 말고, 모르는 항목은 빈 문자열로 둔다."
    )
    return "\n".join(parts)


def build_generic_prompt_section(template_name: str) -> str:
    """TemplateData 없을 때 AI용 일반 틀 필드 가이드 프롬프트를 만듭니다."""
    return (
        f"'{template_name}' 틀 필드 안내:\n"
        "이 틀의 TemplateData가 없으므로, 자료에서 확실히 확인되는 항목만 "
        "fields에 key-value로 넣는다. 추측으로 새 key를 만들지 않는다."
    )


def build_field_prompt_section(template_name: str, templatedata: dict | None = None) -> str:
    """TemplateData 유무에 따라 적절한 틀 필드 프롬프트 섹션을 선택합니다."""
    if templatedata and templatedata.get("params"):
        return build_templatedata_prompt_section(template_name, templatedata)
    return build_generic_prompt_section(template_name)


def valid_field_names(templatedata: dict | None) -> set[str]:
    """TemplateData에서 허용되는 필드명(파라미터명 + 별칭) 집합을 반환합니다."""
    names: set[str] = set()
    for name, p in (templatedata or {}).get("params", {}).items() if templatedata else []:
        names.add(name)
        for alias in p.get("aliases") or []:
            names.add(alias)
    return names


def filter_ai_fields(fields: dict | None, templatedata: dict | None = None) -> dict:
    """AI가 만든 fields에서 빈 값과 틀에 없는 key를 제거해 깨끗한 필드만 남깁니다.

    - 값이 비었거나 공백뿐이면 제거한다.
    - TemplateData가 있으면 허용되지 않은(환각) key를 제거한다.
    """
    cleaned = {str(k): v for k, v in (fields or {}).items() if v is not None and str(v).strip()}
    if templatedata and templatedata.get("params"):
        allowed = valid_field_names(templatedata)
        allowed.update({"정규화 사양", "문서 상태"})
        cleaned = {k: v for k, v in cleaned.items() if k in allowed}
    return cleaned
