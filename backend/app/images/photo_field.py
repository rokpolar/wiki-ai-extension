"""Representative photo fields and preservation checks."""

from __future__ import annotations

import mwparserfromhell

from app.core.errors import AppError
from app.integrations.mediawiki.uploads import REPRESENTATIVE_IMAGE_PARAM_CANDIDATES

PHOTO_PARAMS = REPRESENTATIVE_IMAGE_PARAM_CANDIDATES


def photo_value(wikitext):
    code = mwparserfromhell.parse(wikitext or "")
    for template in code.filter_templates(recursive=False):
        for param in template.params:
            if str(param.name).strip() in PHOTO_PARAMS and str(param.value).strip():
                return str(param.value).strip()
    return ""


def non_photo_parts(wikitext):
    code = mwparserfromhell.parse(wikitext or "")
    templates = []
    for template in list(code.filter_templates(recursive=False)):
        params = [
            (str(param.name).strip(), str(param.value))
            for param in template.params
            if str(param.name).strip() not in PHOTO_PARAMS
        ]
        templates.append((str(template.name).strip(), params))
        code.remove(template)
    categories = [
        str(link.title).strip()
        for link in code.filter_wikilinks()
        if str(link.title).split(":", 1)[0].strip().casefold() in {"category", "분류"}
    ]
    return {"templates": templates, "categories": categories, "body": str(code)}


def same_non_photo(left, right):
    return non_photo_parts(left) == non_photo_parts(right)


def apply_photo_field(wikitext, filename, *, replace_missing=False, image_param="사진"):
    """Add an empty photo, or replace only a filename the caller already proved missing."""
    existing = photo_value(wikitext)
    if existing and not replace_missing:
        return {"wikitext": wikitext, "changed": False, "reason": "existing_photo_kept"}
    if existing and existing.replace("_", " ") == filename.replace("_", " "):
        return {"wikitext": wikitext, "changed": False, "reason": "already_set"}
    code = mwparserfromhell.parse(wikitext or "")
    templates = list(code.filter_templates(recursive=False))
    if not templates:
        raise AppError("photo_template_missing")
    target = templates[0]
    current = None
    for param in target.params:
        if str(param.name).strip() in PHOTO_PARAMS or str(param.name).strip() == image_param:
            current = param
            break
    if current is None:
        target.add(image_param or "사진", filename)
    else:
        # Keep the field's own line break so the next field stays on its own line.
        raw = str(current.value)
        current.value = filename + raw[len(raw.rstrip()) :]
    updated = str(code)
    if not same_non_photo(wikitext, updated):
        raise AppError("article_body_not_preserved")
    return {"wikitext": updated, "changed": True, "reason": "photo_updated"}


def _has_body_file(wikitext: str) -> bool:
    code = mwparserfromhell.parse(wikitext or "")
    for link in code.filter_wikilinks():
        prefix = str(link.title).split(":", 1)[0].strip().casefold()
        if prefix in {"file", "image", "파일", "그림"} and ":" in str(link.title):
            return True
    return "<gallery" in (wikitext or "").casefold()


def _insert_body_thumbnail(wikitext: str, filename: str, caption: str = "") -> str:
    """Insert a MediaWiki thumbnail below the first top-level template when it has no photo field."""
    clean_caption = (caption or "").replace("|", " ").replace("]", "").replace("[", "").strip()
    markup = f"[[파일:{filename}|섬네일|{clean_caption or filename}]]"
    code = mwparserfromhell.parse(wikitext or "")
    templates = list(code.filter_templates(recursive=False))
    if not templates:
        return f"{markup}\n\n{wikitext.lstrip()}" if wikitext.strip() else markup
    first = str(templates[0])
    idx = wikitext.find(first)
    if idx < 0:
        return f"{markup}\n\n{wikitext.lstrip()}"
    end = idx + len(first)
    before = wikitext[:end]
    after = wikitext[end:].lstrip("\n")
    return f"{before}\n{markup}\n\n{after}" if after else f"{before}\n{markup}\n"


def reflect_empty_photo(wikitext, selection, *, image_param="사진", caption=""):
    filename = (selection or {}).get("filename") or ""
    if not filename or photo_value(wikitext or ""):
        return wikitext or ""
    if image_param is None:
        if _has_body_file(wikitext or ""):
            return wikitext or ""
        return _insert_body_thumbnail(wikitext or "", filename, caption)
    try:
        return apply_photo_field(wikitext or "", filename, image_param=image_param)["wikitext"]
    except ValueError:
        return wikitext or ""
