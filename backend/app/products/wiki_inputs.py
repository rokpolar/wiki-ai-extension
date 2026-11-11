"""Small shared input checks for wiki commands."""

from app.products.templates import is_template_allowed, normalize_template_name


def required_title(page_title: str) -> str:
    title = page_title.strip()
    if not title:
        raise ValueError("문서 제목이 비어 있습니다.")
    return title


def allowed_template(template_name: str) -> str:
    name = normalize_template_name(template_name)
    if not name or not is_template_allowed(name):
        raise ValueError(f"허용되지 않은 틀입니다: {template_name}")
    return name
