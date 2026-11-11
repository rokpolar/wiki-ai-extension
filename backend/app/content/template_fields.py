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
