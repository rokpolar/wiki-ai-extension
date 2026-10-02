import re

import mwparserfromhell

_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
# ## 이상만 변환 (단일 #는 위키 번호 목록과 겹치므로 건드리지 않음)
_MD_HEADING_RE = re.compile(r"^(#{2,6})\s+(.+?)\s*#*$", re.MULTILINE)
_MD_BULLET_RE = re.compile(r"^(\s*)[-+]\s+", re.MULTILINE)


def _heading_to_wiki(match: re.Match) -> str:
    """마크다운 헤딩(#)을 미디어위키 헤딩(==)으로 변환한다."""
    level = max(2, len(match.group(1)))
    title = match.group(2).strip().rstrip("#").strip()
    eq = "=" * level
    return f"{eq} {title} {eq}"


def strip_markdown_artifacts(text: str | None) -> str:
    """AI가 출력한 마크다운 문법을 미디어위키 문법으로 바꾸거나 제거한다.

    30B급 모델이 종종 위키 문법 대신 마크다운(**굵게**, ## 제목, - 목록 등)을
    출력하므로, 업로드 직전에 안전하게 정리한다.
    """
    if not text:
        return ""
    s = text
    # 마크다운 링크 [text](url) → 위키 [url text] (별표 변환보다 먼저)
    s = _MD_LINK_RE.sub(r"[\2 \1]", s)
    # 마크다운 굵게 **text** → 위키 '''text'''
    s = _MD_BOLD_RE.sub(r"'''\1'''", s)
    # 줄 시작 마크다운 헤딩 ## 제목 → == 제목 ==
    s = _MD_HEADING_RE.sub(_heading_to_wiki, s)
    # 줄 시작 마크다운 불릿 "- "/"+ " → 위키 "* "
    s = _MD_BULLET_RE.sub(r"\1* ", s)
    return s


def _ensure_section_header(body: str) -> str:
    """본문에 == 섹션 == 헤더가 하나도 없으면 전체를 '개요' 섹션으로 감싼다.

    이전에는 강제로 빈 두 번째 섹션을 덧붙였지만, 빈 섹션이 문서를 지저분하게 만들어
    섹션이 전혀 없을 때만 '개요' 헤더를 붙이도록 단순화한다.
    """
    if not body.strip():
        return body
    has_section = re.search(r"^==\s*.+\s*==$", body, flags=re.MULTILINE)
    if has_section:
        return body
    return f"== 개요 ==\n{body}"


def _normalize_template_name(name: str) -> str:
    """틀 이름을 비교용으로 정규화한다('틀:인물정보' → '인물정보')."""
    n = str(name).strip()
    for prefix in ("틀:", "Template:", "template:"):
        if n.startswith(prefix):
            n = n[len(prefix) :]
            break
    return n.strip().replace("_", " ").casefold()


_SECTION_HEADING_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.MULTILINE)


def outline_sections(wikitext: str, *, preview_chars: int = 160) -> list[dict]:
    """위키 본문을 섹션 목록으로 나눈다.

    첫 문단(인포박스 포함)은 heading이 빈 lead다. preview는 그 섹션 앞부분이라
    새 정보를 어느 제목 아래에 넣을지 고르는 데 쓴다.
    """
    text = wikitext or ""
    matches = list(_SECTION_HEADING_RE.finditer(text))
    chunks: list[tuple[str, int, str]] = []
    if not matches:
        if text.strip():
            chunks.append(("", 0, text.strip()))
    else:
        lead = text[: matches[0].start()].strip()
        if lead:
            chunks.append(("", 0, lead))
        for index, match in enumerate(matches):
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            chunks.append((match.group(2).strip(), len(match.group(1)), text[start:end].strip()))

    sections: list[dict] = []
    for heading, level, body in chunks:
        preview = " ".join(body.split())
        if len(preview) > preview_chars:
            preview = preview[:preview_chars].rstrip() + "…"
        sections.append({"heading": heading, "level": level, "preview": preview})
    return sections


def list_templates(existing_wikitext: str) -> list[dict]:
    """본문 최상위 틀 호출 목록을 [{name, params{이름: 값}}] 형태로 반환한다."""
    code = mwparserfromhell.parse(existing_wikitext or "")
    result: list[dict] = []
    for tpl in code.filter_templates(recursive=False):
        params = {str(p.name).strip(): str(p.value).strip() for p in tpl.params}
        result.append({"name": str(tpl.name).strip(), "params": params})
    return result


def _set_param_value(param, new_value: str) -> None:
    """기존 파라미터의 후행 공백(줄바꿈)을 보존하며 값을 설정한다."""
    original = str(param.value)
    trailing = original[len(original.rstrip()) :]
    param.value = new_value + trailing


def set_infobox_params(
    existing_wikitext: str,
    template_name: str,
    new_fields: dict,
    *,
    overwrite: bool = False,
) -> tuple[str, list[str]]:
    """대상 틀의 파라미터를 new_fields 값으로 설정한다.

    overwrite=False이면 값이 이미 있는 파라미터는 건드리지 않는다.
    """
    if not new_fields:
        return existing_wikitext, []

    code = mwparserfromhell.parse(existing_wikitext or "")
    target = _normalize_template_name(template_name)
    updated: list[str] = []

    for tpl in code.filter_templates(recursive=False):
        if _normalize_template_name(str(tpl.name)) != target:
            continue
        for key, value in new_fields.items():
            if value is None or not str(value).strip():
                continue
            clean_value = strip_markdown_artifacts(str(value)).strip()
            if tpl.has(key):
                if not overwrite and str(tpl.get(key).value).strip():
                    continue
                _set_param_value(tpl.get(key), clean_value)
            else:
                tpl.add(key, clean_value)
            updated.append(key)
        break

    return str(code), updated


def fill_empty_infobox_params(
    existing_wikitext: str,
    template_name: str,
    new_fields: dict,
) -> tuple[str, list[str]]:
    """대상 틀에서 부재하거나 공백인 파라미터만 new_fields 값으로 채운다."""
    return set_infobox_params(existing_wikitext, template_name, new_fields, overwrite=False)


def build_gallery_section(filenames: list[str]) -> str:
    """업로드된 파일명 목록으로 == 갤러리 == 섹션 wikitext를 만든다. 비면 빈 문자열."""
    names = [n for n in (filenames or []) if n and str(n).strip()]
    if not names:
        return ""
    lines = ["== 갤러리 ==", "<gallery>"]
    lines.extend(f"파일:{n}" for n in names)
    lines.append("</gallery>")
    return "\n".join(lines)


def generate_wikitext(template_name: str, fields: dict, body_wikitext: str | None = None) -> str:
    """JSON 데이터를 미디어위키 템플릿 문법으로 변환합니다."""
    lines = [f"{{{{{template_name}"]
    for key, value in fields.items():
        if value is None or not str(value).strip():
            continue
        clean_value = strip_markdown_artifacts(str(value)).strip()
        lines.append(f"|{key}={clean_value}")
    lines.append("}}")
    template_text = "\n".join(lines)
    body = _ensure_section_header(strip_markdown_artifacts(body_wikitext).strip())
    if not body:
        return template_text
    return f"{template_text}\n\n{body}"
