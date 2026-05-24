def generate_wikitext(template_name: str, fields: dict) -> str:
    """JSON 데이터를 미디어위키 템플릿 문법으로 변환합니다."""
    lines = [f"{{{{{template_name}"]
    for key, value in fields.items():
        lines.append(f"|{key}={value}")
    lines.append("}}")
    return "\n".join(lines)
