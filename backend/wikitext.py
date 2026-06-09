import re


def _ensure_min_sections(body: str, min_sections: int = 2) -> str:
    """body_wikitext에 == 섹션 ==이 부족하면 기본 섹션을 붙여 최소 개수를 보장한다."""
    count = len(re.findall(r"^==\s*.+\s*==$", body, flags=re.MULTILINE))
    if count >= min_sections:
        return body

    # 섹션이 하나도 없으면 전체 본문을 '개요'로 감싼다
    if count == 0:
        body = f"== 개요 ==\n{body}"
        count = 1

    # 아직 부족하면 '설명' 섹션을 추가한다
    if count < min_sections:
        body = body.rstrip("\n") + "\n\n== 설명 ==\n"

    return body


def generate_wikitext(template_name: str, fields: dict, body_wikitext: str | None = None) -> str:
    """JSON 데이터를 미디어위키 템플릿 문법으로 변환합니다."""
    lines = [f"{{{{{template_name}"]
    for key, value in fields.items():
        lines.append(f"|{key}={value}")
    lines.append("}}")
    template_text = "\n".join(lines)
    body = _ensure_min_sections((body_wikitext or "").strip())
    if not body:
        return template_text
    return f"{template_text}\n\n{body}"
