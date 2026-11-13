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


def apply_photo_field(wikitext, filename, *, replace_missing=False):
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
        if str(param.name).strip() in PHOTO_PARAMS:
            current = param
            break
    if current is None:
        target.add("사진", filename)
    else:
        current.value = filename
    updated = str(code)
    if not same_non_photo(wikitext, updated):
        raise AppError("article_body_not_preserved")
    return {"wikitext": updated, "changed": True, "reason": "photo_updated"}


def reflect_empty_photo(wikitext, selection):
    filename = (selection or {}).get("filename") or ""
    if not filename or photo_value(wikitext or ""):
        return wikitext or ""
    try:
        return apply_photo_field(wikitext or "", filename)["wikitext"]
    except ValueError:
        return wikitext or ""
