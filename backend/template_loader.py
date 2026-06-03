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


def build_generic_prompt_section(template_name: str) -> str:
    """TemplateData 없을 때 AI용 일반 틀 필드 가이드 프롬프트를 만듭니다."""
    parts = [f"틀 '{template_name}' 필드 가이드:"]
    parts.append(
        "- 위키 TemplateData가 없으므로, 원본 내용에서 틀에 맞는 key-value를 추출하세요. "
        "추측으로 새 키를 만들지 말고, 확실한 정보만 넣으세요."
    )
    return "\n".join(parts)


def build_field_prompt_section(template_name: str, templatedata: dict | None = None) -> str:
    """TemplateData 유무에 따라 적절한 틀 필드 프롬프트 섹션을 선택합니다."""
    if templatedata and templatedata.get("params"):
        return build_templatedata_prompt_section(template_name, templatedata)
    return build_generic_prompt_section(template_name)
