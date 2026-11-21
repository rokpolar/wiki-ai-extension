def valid_field_names(templatedata: dict | None) -> set[str]:
    """Return allowed TemplateData parameter names and aliases."""
    names: set[str] = set()
    for name, p in (templatedata or {}).get("params", {}).items() if templatedata else []:
        names.add(name)
        for alias in p.get("aliases") or []:
            names.add(alias)
    return names


def filter_ai_fields(fields: dict | None, templatedata: dict | None = None) -> dict:
    """Remove empty/whitespace-only AI fields and keys absent from the supplied TemplateData."""
    cleaned = {str(k): v for k, v in (fields or {}).items() if v is not None and str(v).strip()}
    if templatedata and templatedata.get("params"):
        allowed = valid_field_names(templatedata)
        allowed.update({"버전", "정규화 사양", "문서 상태"})
        cleaned = {k: v for k, v in cleaned.items() if k in allowed}
    return cleaned
