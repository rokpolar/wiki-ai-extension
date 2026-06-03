def generate_wikitext(template_name: str, fields: dict, body_wikitext: str | None = None) -> str:
    """JSON 데이터를 미디어위키 템플릿 문법으로 변환합니다."""
    lines = [f"{{{{{template_name}"]
    for key, value in fields.items():
        lines.append(f"|{key}={value}")
    lines.append("}}")
    template_text = "\n".join(lines)
    body = (body_wikitext or "").strip()
    if not body:
        return template_text
    return f"{template_text}\n\n{body}"
