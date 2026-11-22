import re

import mwparserfromhell

from app.wikitext.infobox import params_of

_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
# Convert ## and deeper headings only; a single # is a Wiki numbered list.
_MD_HEADING_RE = re.compile(r"^(#{2,6})\s+(.+?)\s*#*$", re.MULTILINE)
_MD_BULLET_RE = re.compile(r"^(\s*)[-+]\s+", re.MULTILINE)


def _heading_to_wiki(match: re.Match) -> str:
    """Convert Markdown headings (#) to MediaWiki headings (==)."""
    level = max(2, len(match.group(1)))
    title = match.group(2).strip().rstrip("#").strip()
    eq = "=" * level
    return f"{eq} {title} {eq}"


def strip_markdown_artifacts(text: str | None) -> str:
    """Convert or remove Markdown produced by AI before upload. Models may emit Markdown bold,
    headings and lists instead of Wiki syntax.
    """
    if not text:
        return ""
    s = text
    # Convert Markdown [text](url) to Wiki [url text] before handling asterisks.
    s = _MD_LINK_RE.sub(r"[\2 \1]", s)
    # Convert Markdown **text** to Wiki bold markup.
    s = _MD_BOLD_RE.sub(r"'''\1'''", s)
    # Convert line-start Markdown ## headings to == headings ==.
    s = _MD_HEADING_RE.sub(_heading_to_wiki, s)
    # Convert line-start Markdown "- "/"+ " bullets to Wiki "* ".
    return _MD_BULLET_RE.sub(r"\1* ", s)


def _ensure_section_header(body: str) -> str:
    """Add the overview section header only when no == section == header exists. Do not append
    an empty second section.
    """
    if not body.strip():
        return body
    has_section = re.search(r"^==\s*.+\s*==$", body, flags=re.MULTILINE)
    if has_section:
        return body
    return f"== 개요 ==\n{body}"


def list_templates(existing_wikitext: str) -> list[dict]:
    """Return top-level template calls as a list of {name, params} dictionaries."""
    code = mwparserfromhell.parse(existing_wikitext or "")
    result: list[dict] = []
    for tpl in code.filter_templates(recursive=False):
        params = params_of(tpl)
        result.append({"name": str(tpl.name).strip(), "params": params})
    return result


def _infobox_text(template_name: str, fields: dict) -> str:
    lines = [f"{{{{{template_name}"]
    for key, value in fields.items():
        if value is None or not str(value).strip():
            continue
        clean_value = strip_markdown_artifacts(str(value)).strip()
        lines.append(f"|{key}={clean_value}")
    lines.append("}}")
    return "\n".join(lines)


def generate_wikitext(
    template_name: str, fields: dict | list[dict], body_wikitext: str | None = None
) -> str:
    """Convert JSON data to MediaWiki template syntax. A list of field dicts writes one
    infobox each, in order, for a page with one infobox per hardware revision.
    """
    boxes = [fields] if isinstance(fields, dict) else fields
    template_text = "\n".join(_infobox_text(template_name, box) for box in boxes)
    body = _ensure_section_header(strip_markdown_artifacts(body_wikitext).strip())
    if not body:
        return template_text
    return f"{template_text}\n\n{body}"
