"""Read a page for editing and save it through the single V2 write path.

The model sees clean wikitext: the generated hidden infobox fields (`정규화 사양`, `SKU 사양`)
are left out of reads and restored by the server from the latest revision before every save.
`save_page` covers four modes over one guarded path: whole page, one section replaced, one
section appended, or only a photo inserted. Every mode keeps the #89 protections: main
namespace only, no AI edits to review pages, a failed revision read is never an empty page,
no duplicate product page on create, a revision lock on edit, and an idempotent recovery when
a save may already have landed.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

import mwparserfromhell

from app.core.hashing import sha256_text
from app.core.titles import has_review_list, is_review_title, same_title, template_name
from app.images.photo_field import PHOTO_PARAMS, photo_value, reflect_empty_photo
from app.integrations.mediawiki import get_template_data
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError, WikiPermissionError
from app.integrations.mediawiki.fileinfo import normalize_file_name, verify_wiki_file
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
    create_page,
    get_page_snapshot,
    update_page,
)
from app.integrations.mediawiki.uploads import template_image_param
from app.integrations.mediawiki.urls import page_url, with_query
from app.policy.validate import validate_draft
from app.products.infobox import category_for_template
from app.products.normalize import identity_key
from app.products.page_identity import strip_maker
from app.products.revision_boxes import name_key
from app.products.rows import plain
from app.products.search import product_title_index
from app.wiki.infobox_normalize import normalize_product_infoboxes
from app.wikitext.patches import section_spans

HIDDEN_PARAMS = ("정규화 사양", "SKU 사양")
# New sections go before these closing sections.
TAIL_SECTIONS = frozenset({"각주", "같이 보기", "외부 링크", "출처", "참고 문헌", "후기"})
_FILE_PREFIXES = frozenset({"파일", "file", "그림", "image"})
_REDIRECT_PREFIXES = ("#redirect", "#넘겨주기")
_CATEGORY_LINE = re.compile(r"(?:\[\[\s*(?:분류|category)\s*:[^\[\]]*\]\]\s*)+", re.IGNORECASE)
_MAX_FILE_CHECKS = 20
_MAX_GALLERY_FILES = 20
_MAX_SIMILAR = 10
# Shortest maker-less model key that alone proves a duplicate product page.
MIN_MODEL_KEY = 4


class SaveRefused(Exception):
    """A save that stopped before any write; the details go back to the caller as data."""

    def __init__(self, code: str, message: str, *, transient: bool = False, **details: Any):
        super().__init__(message)
        self.code = code
        self.transient = transient
        self.details = details

    def as_result(self) -> dict:
        return {
            "saved": False,
            "published": False,
            "error_code": self.code,
            "message": str(self),
            "transient": self.transient,
            **self.details,
        }


# Title and template helpers.


def clean_title(page_title: str) -> str:
    title = " ".join(str(page_title or "").replace("_", " ").split())
    if not title:
        raise SaveRefused("invalid_request", "문서 제목이 비어 있습니다.")
    return title


def _top_templates(code) -> list:
    return list(code.filter_templates(recursive=False))


def _product_boxes(code) -> list:
    return [t for t in _top_templates(code) if category_for_template(str(t.name))]


def _infobox_nodes(code) -> list:
    """Product infoboxes, or the page's first top-level template when it has none."""
    return _product_boxes(code) or _top_templates(code)[:1]


def _param_text(template, name: str) -> str:
    return str(template.get(name).value).strip() if template.has(name) else ""


def _fields(template) -> dict[str, str]:
    return {
        str(param.name).strip(): str(param.value).strip()
        for param in template.params
        if not str(param.name).strip().isdigit()
    }


def _links(code, prefixes) -> set[str]:
    return {
        str(link.title).strip()
        for link in code.filter_wikilinks()
        if ":" in str(link.title)
        and str(link.title).split(":", 1)[0].strip().casefold() in prefixes
    }


def _body_files(code) -> list[str]:
    return [
        name
        for title in _links(code, _FILE_PREFIXES)
        if (name := normalize_file_name(title.split(":", 1)[1]))
    ]


def _is_redirect(wikitext: str) -> bool:
    return (wikitext or "").lstrip().casefold().startswith(_REDIRECT_PREFIXES)


# Hidden infobox fields.


def strip_hidden_params(wikitext: str) -> tuple[str, list[str]]:
    """The wikitext without generated hidden infobox fields, and the names left out."""
    code = mwparserfromhell.parse(wikitext or "")
    omitted: list[str] = []
    for template in _top_templates(code):
        for name in HIDDEN_PARAMS:
            for _ in range(10):
                if not template.has(name):
                    break
                template.remove(name)
                if name not in omitted:
                    omitted.append(name)
    return str(code), omitted


def _box_label(template) -> str:
    return name_key(plain(_param_text(template, "버전")))


def restore_hidden_params(old: str, new: str) -> tuple[str, list[str], list[str]]:
    """Copy each hidden field of the latest revision back into the matching infobox (same
    `버전`, else same position). Hidden fields the model wrote itself are dropped: the server
    never creates new generated data.
    """
    old_boxes = _product_boxes(mwparserfromhell.parse(old or ""))
    code = mwparserfromhell.parse(new or "")
    new_boxes = _product_boxes(code)
    by_label = {_box_label(box): box for box in old_boxes if _box_label(box)}
    restored: list[str] = []
    ignored: list[str] = []
    for index, box in enumerate(new_boxes):
        label = _box_label(box)
        source = by_label.get(label) if label else None
        if source is None and index < len(old_boxes):
            source = old_boxes[index]
        for name in HIDDEN_PARAMS:
            kept = _param_text(source, name) if source is not None else ""
            if kept:
                if _param_text(box, name) != kept:
                    box.add(name, kept)
                    restored.append(name)
            elif box.has(name):
                box.remove(name)
                ignored.append(name)
    return str(code), sorted(set(restored)), sorted(set(ignored))


def _normalize_infobox_name(code, page_title: str) -> str:
    """Prefix the manufacturer when `이름` is the exact model without it. Returns the old name."""
    boxes = _product_boxes(code)
    if not boxes or not boxes[0].has("이름"):
        return ""
    actual = plain(_param_text(boxes[0], "이름"))
    maker = plain(_param_text(boxes[0], "제조사"))
    title_key, actual_key = identity_key(page_title), identity_key(actual)
    if not actual_key or not maker or actual_key == title_key:
        return ""
    if strip_maker(title_key, maker) != actual_key:
        return ""
    for box in boxes:
        if box.has("이름") and identity_key(plain(_param_text(box, "이름"))) == actual_key:
            raw = str(box.get("이름").value)
            box.get("이름").value = page_title + raw[len(raw.rstrip()) :]
    return actual


# Sections.


def _heading_key(text: str) -> str:
    cleaned = str(text or "").strip().strip("=").strip()
    return " ".join(mwparserfromhell.parse(cleaned).strip_code().split()).casefold()


def _heading_start(text: str, span: dict) -> int:
    return text.rfind("\n", 0, span["body_start"]) + 1


def _without_own_heading(body: str, title: str) -> str:
    lines = (body or "").strip().splitlines()
    if lines and lines[0].strip().startswith("=") and _heading_key(lines[0]) == _heading_key(title):
        lines = lines[1:]
    return "\n".join(lines).strip()


def _section_titles(text: str, revision_id) -> list[str]:
    return [span["heading"] for span in section_spans(text, revision_id)]


def replace_section(text: str, revision_id, section_title: str, body: str) -> str:
    """Replace one section's body. A body with its own subheadings replaces the subsections
    too; otherwise subsections stay as they are.
    """
    spans = section_spans(text, revision_id)
    wanted = _heading_key(section_title)
    matches = [i for i, span in enumerate(spans) if _heading_key(span["heading"]) == wanted]
    if not matches:
        raise SaveRefused(
            "section_not_found",
            f"'{section_title}' 섹션이 없습니다. 새 섹션은 append_section으로 추가하세요.",
            sections=_section_titles(text, revision_id),
        )
    if len(matches) > 1:
        raise SaveRefused(
            "section_ambiguous",
            f"'{section_title}' 섹션이 여러 개입니다. 전체 wikitext로 저장하세요.",
            sections=_section_titles(text, revision_id),
        )
    index = matches[0]
    span = spans[index]
    new_body = _without_own_heading(body, section_title)
    end = span["body_end"]
    if mwparserfromhell.parse(new_body).filter_headings():
        end = len(text)
        for later in spans[index + 1 :]:
            if later["level"] <= span["level"]:
                end = _heading_start(text, later)
                break
    tail = text[end:]
    replacement = "\n" + new_body + "\n" + ("\n" if tail.strip() else "")
    return text[: span["body_start"]] + replacement + tail.lstrip("\n")


def _trailing_block_start(text: str) -> int:
    """Where trailing category links (and blank lines) at the very end of the page begin."""
    lines = text.splitlines(keepends=True)
    index = len(lines)
    while index > 0:
        line = lines[index - 1].strip()
        if not line or _CATEGORY_LINE.fullmatch(line):
            index -= 1
            continue
        break
    return sum(len(line) for line in lines[:index])


def append_section(text: str, revision_id, title: str, body: str) -> str:
    """Add a level-2 section before the closing sections (각주, 같이 보기, 외부 링크 …)."""
    heading = str(title or "").strip().strip("=").strip()
    if not heading:
        raise SaveRefused("invalid_request", "append_section에 새 섹션 제목을 주세요.")
    spans = section_spans(text, revision_id)
    if any(_heading_key(span["heading"]) == _heading_key(heading) for span in spans):
        raise SaveRefused(
            "section_exists",
            f"'{heading}' 섹션이 이미 있습니다. 내용을 바꾸려면 section_title을 쓰세요.",
            sections=[span["heading"] for span in spans],
        )
    block = f"== {heading} ==\n{_without_own_heading(body, heading)}\n"
    tail = next(
        (
            span
            for span in spans
            if span["level"] <= 2 and _heading_key(span["heading"]) in TAIL_SECTIONS
        ),
        None,
    )
    at = _heading_start(text, tail) if tail else _trailing_block_start(text)
    head, rest = text[:at].rstrip("\n"), text[at:].lstrip("\n")
    joined = (head + "\n\n" if head else "") + block
    return joined + ("\n" + rest if rest.strip() else "")


# Photo.


def _template_info(code) -> tuple[str | None, dict | None, str | None, bool]:
    """(template name, TemplateData, photo parameter or None, is a product infobox)."""
    boxes = _product_boxes(code)
    nodes = boxes or _top_templates(code)[:1]
    if not nodes:
        return None, None, None, False
    name = template_name(str(nodes[0].name))
    data = get_template_data(name)
    return name, data, template_image_param(data) if boxes else None, bool(boxes)


def apply_photo(text: str, filename: str, page_title: str, image_param: str | None) -> dict:
    """Insert a verified wiki file: into an empty infobox photo field, or as a thumbnail under
    the infobox when the template has no photo field. An existing photo is never replaced.
    """
    checked = verify_wiki_file(filename)
    if checked.get("status") != "verified":
        raise SaveRefused(
            "photo_not_found",
            f"위키에 '{filename}' 파일이 없습니다. upload_wiki_image가 돌려준 filename을 쓰세요.",
            filename=filename,
        )
    name = checked["filename"]
    updated = reflect_empty_photo(
        text, {"filename": name}, image_param=image_param, caption=page_title
    )
    if updated != text:
        placement = "infobox" if image_param and photo_value(updated) else "thumbnail"
        return {"wikitext": updated, "filename": name, "applied": True, "placement": placement}
    return {"wikitext": text, "filename": name, "applied": False, "reason": "existing_photo_kept"}


def _existing_file_keys(text: str, image_param: str | None) -> set[str]:
    code = mwparserfromhell.parse(text or "")
    found = set(_body_files(code))
    for template in _top_templates(code):
        for param in template.params:
            key = str(param.name).strip()
            if key in PHOTO_PARAMS or (image_param and key == image_param):
                if value := normalize_file_name(str(param.value)):
                    found.add(value)
    for gallery in re.finditer(r"<gallery\b[^>]*>(.*?)</gallery>", text or "", re.DOTALL | re.I):
        for line in gallery.group(1).splitlines():
            entry = line.split("|", 1)[0].strip()
            if ":" in entry and entry.split(":", 1)[0].strip().casefold() in _FILE_PREFIXES:
                entry = entry.split(":", 1)[1]
            if value := normalize_file_name(entry):
                found.add(value)
    return {name.replace("_", " ").casefold() for name in found}


def apply_gallery(
    text: str, filenames: list[str], revision_id, image_param: str | None = None
) -> dict:
    """Insert verified wiki files into a == 사진 == gallery section without duplicating files."""
    raw_names = list(
        dict.fromkeys(
            str(name or "").strip() for name in (filenames or []) if str(name or "").strip()
        )
    )[:_MAX_GALLERY_FILES]
    if not raw_names:
        return {"wikitext": text, "filenames": [], "applied": False}
    existing = _existing_file_keys(text, image_param)
    verified: list[str] = []
    seen_keys = set(existing)
    for raw in raw_names:
        checked = verify_wiki_file(raw)
        if checked.get("status") != "verified":
            raise SaveRefused(
                "photo_not_found",
                f"위키에 '{raw}' 파일이 없습니다. upload_wiki_image가 돌려준 filename을 쓰세요.",
                filename=raw,
            )
        name = checked["filename"]
        key = name.replace("_", " ").casefold()
        if key in seen_keys:
            continue
        seen_keys.add(key)
        verified.append(name)
    if not verified:
        return {"wikitext": text, "filenames": [], "applied": False}

    lines = "\n".join(f"파일:{name}" for name in verified)
    gallery_block = f'<gallery mode="packed" heights="200">\n{lines}\n</gallery>'
    spans = section_spans(text, revision_id)
    photo_span = next((s for s in spans if _heading_key(s["heading"]) == "사진"), None)
    if photo_span is not None:
        section_body = text[photo_span["body_start"] : photo_span["body_end"]]
        close_match = re.search(r"</gallery\s*>", section_body, re.IGNORECASE)
        if close_match:
            pos = photo_span["body_start"] + close_match.start()
            prefix = text[:pos].rstrip("\n")
            updated = f"{prefix}\n{lines}\n{text[pos:]}"
        else:
            pos = photo_span["body_end"]
            head = text[:pos].rstrip("\n")
            tail = text[pos:].lstrip("\n")
            updated = f"{head}\n\n{gallery_block}\n" + (f"\n{tail}" if tail.strip() else "")
    else:
        updated = append_section(text, revision_id, "사진", gallery_block)
    return {"wikitext": updated, "filenames": verified, "applied": True}


def _new_file_references(old: str, new: str, image_param: str | None) -> list[str]:
    def names(text):
        code = mwparserfromhell.parse(text or "")
        found = set(_body_files(code))
        for template in _top_templates(code):
            for param in template.params:
                key = str(param.name).strip()
                if key in PHOTO_PARAMS or (image_param and key == image_param):
                    if value := normalize_file_name(str(param.value)):
                        found.add(value)
        return {name.replace("_", " ") for name in found}

    return sorted(names(new) - names(old))


# Validation and change summary.


def _slim(issue: dict) -> dict:
    out = {"code": issue["code"], "message": str(issue.get("message", ""))}
    out["message"] = out["message"].replace(
        "edit_policy=replace로 준비하세요", "allow_section_delete=true로 다시 저장하세요"
    )
    for key in ("field", "items", "kind", "line"):
        if issue.get(key):
            out[key] = issue[key]
    return out


def _check(
    new: str,
    old: str,
    *,
    creating: bool,
    allow_section_delete: bool,
    tname: str | None,
    templatedata: dict | None,
    image_param: str | None,
) -> tuple[list[dict], list[dict]]:
    code = mwparserfromhell.parse(new)
    boxes = _product_boxes(code)
    validation = validate_draft(
        new,
        template_name=tname,
        image_param=image_param,
        mode="new" if creating else "edit",
        base_wikitext=old,
        templatedata=templatedata,
        fields=[_fields(box) for box in boxes] if boxes else None,
        edit_policy="replace" if allow_section_delete else "preserve",
    )
    errors: list[dict] = []
    warnings: list[dict] = []
    for item in validation["errors"]:
        (warnings if item["code"] == "missing_required_field" else errors).append(_slim(item))
    unknown = []
    for item in validation["warnings"]:
        if item["code"] == "unsupported_field":
            if item.get("field") not in HIDDEN_PARAMS:
                unknown.append(item.get("field"))
        else:
            warnings.append(_slim(item))
    if unknown:
        warnings.append(
            {
                "code": "unknown_params",
                "message": "틀(TemplateData)에 없는 칸입니다. get_wiki_template으로 칸 이름을 확인하세요.",
                "items": unknown,
            }
        )
    if not creating and has_review_list(old) and not has_review_list(new):
        errors.append(
            {
                "code": "review_list_removed",
                "message": ReviewPageError.MESSAGES["review_list_removed"],
            }
        )
    return errors, warnings


def _sections_by_title(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for span in section_spans(text, 0):
        found.setdefault(_heading_key(span["heading"]), []).append(span["body_hash"])
    return found


def changes(old: str, new: str) -> dict:
    """What a save changes: infobox fields, added and changed sections and the size."""
    old_boxes = [_fields(b) for b in _infobox_nodes(mwparserfromhell.parse(old or ""))]
    new_boxes = [_fields(b) for b in _infobox_nodes(mwparserfromhell.parse(new or ""))]
    changed: set[str] = set()
    for index in range(max(len(old_boxes), len(new_boxes))):
        before = old_boxes[index] if index < len(old_boxes) else {}
        after = new_boxes[index] if index < len(new_boxes) else {}
        changed |= {k for k in set(before) | set(after) if before.get(k, "") != after.get(k, "")}
    changed -= set(HIDDEN_PARAMS)
    before_sections, after_sections = _sections_by_title(old), _sections_by_title(new)
    titles = {span["heading"]: _heading_key(span["heading"]) for span in section_spans(new, 0)}
    added = [title for title, key in titles.items() if key not in before_sections]
    altered = [
        title
        for title, key in titles.items()
        if key in before_sections and Counter(before_sections[key]) != Counter(after_sections[key])
    ]
    visible_old, _ = strip_hidden_params(old)
    visible_new, _ = strip_hidden_params(new)
    return {
        "changed_infobox_fields": sorted(changed),
        "sections_added": added,
        "sections_changed": altered,
        "char_delta": len(visible_new) - len(visible_old),
    }


# Duplicate detection for new pages (#89).


def duplicate_check(page_title: str, new: str) -> dict:
    """Existing titles naming the same product, and similar titles worth a look.

    Only product pages (with a product infobox) are checked; an exact title is already
    refused by createonly. The whole normalized title (maker, spacing and case aside) always
    counts as a duplicate. The model name without the maker counts only when it has at least
    MIN_MODEL_KEY characters; a shorter one (Air, S1) is only similar. An unreadable title
    index is reported, not proof of no duplicate.
    """
    boxes = _product_boxes(mwparserfromhell.parse(new or ""))
    if not boxes:
        return {"duplicates": [], "similar": [], "complete": True, "error": None, "checked": False}
    titles, complete, error = product_title_index()
    maker = plain(_param_text(boxes[0], "제조사"))
    key = identity_key(page_title)
    model = strip_maker(key, maker) if maker else key
    duplicates: list[str] = []
    similar: list[str] = []
    for title in titles:
        if same_title(title, page_title):
            continue
        other = identity_key(title)
        if not other:
            continue
        other_model = strip_maker(other, maker) if maker else other
        if other == key or (other_model == model and len(model) >= MIN_MODEL_KEY):
            duplicates.append(title)
        elif other_model == model or (
            len(model) >= 3
            and len(other_model) >= 3
            and (model in other_model or other_model in model)
        ):
            similar.append(title)
    return {
        "duplicates": duplicates,
        "similar": similar[:_MAX_SIMILAR],
        "complete": bool(complete),
        "error": error,
        "checked": True,
    }


# Revision reads used to prove an uncertain save.


def _latest_revision(title: str, wiki_cookies: dict) -> dict | None:
    """The latest revision's author and text, or None when it cannot be read."""
    try:
        payload = WikiApi(cookies=wiki_cookies, timeout=15).get(
            action="query",
            prop="revisions|info",
            inprop="url",
            titles=title,
            rvprop="ids|timestamp|user|content",
            rvslots="main",
        )
    except WikiApiError:
        return None
    pages = payload.get("query", {}).get("pages", [])
    page = pages[0] if pages else {}
    revision = (page.get("revisions") or [{}])[0]
    slot = (revision.get("slots") or {}).get("main") or {}
    content = slot.get("content", revision.get("content"))
    if page.get("missing") or not isinstance(revision.get("revid"), int) or content is None:
        return None
    name = page.get("title") or title
    return {
        "user": str(revision.get("user") or ""),
        "content": content,
        "snapshot": PageSnapshot(
            name,
            True,
            revision["revid"],
            revision.get("timestamp"),
            content,
            with_query(page.get("fullurl") or page_url(name), oldid=revision["revid"]),
            page.get("pageid"),
            page.get("ns"),
        ),
    }


def _applied_by_us(title: str, text: str, session) -> PageSnapshot | None:
    """The latest revision when the connected account saved exactly this text."""
    latest = _latest_revision(title, session.wiki_cookies)
    if (
        latest
        and same_title(latest["user"], session.username)
        and sha256_text(latest["content"].strip()) == sha256_text(text.strip())
    ):
        return latest["snapshot"]
    return None


# Read.


def page_photo(wikitext: str) -> str:
    code = mwparserfromhell.parse(wikitext or "")
    value = photo_value(wikitext)
    if value:
        return normalize_file_name(value) or value
    files = _body_files(code)
    return files[0] if files else ""


def get_page_for_edit(page_title: str, *, wiki_cookies: dict | None) -> dict:
    """The latest revision as clean wikitext without hidden generated infobox fields."""
    title = clean_title(page_title)
    snapshot = get_page_snapshot(title, wiki_cookies=wiki_cookies)
    editable = (snapshot.namespace or 0) == 0 and not is_review_title(
        snapshot.page_title, namespace=snapshot.namespace or 0
    )
    result: dict[str, Any] = {
        "page_title": snapshot.page_title,
        "exists": snapshot.exists,
        "page_id": snapshot.page_id,
        "namespace": snapshot.namespace,
        "revision_id": snapshot.revision_id,
        "revision_timestamp": snapshot.revision_timestamp,
        "url": snapshot.url,
        "editable": editable,
    }
    if not snapshot.exists:
        return {
            **result,
            "wikitext": "",
            "templates": [],
            "sections": [],
            "has_photo": False,
            "photo_filename": "",
            "hidden_params_omitted": [],
        }
    clean, omitted = strip_hidden_params(snapshot.wikitext)
    photo = page_photo(snapshot.wikitext)
    code = mwparserfromhell.parse(snapshot.wikitext)
    return {
        **result,
        "wikitext": clean,
        "templates": [
            {"name": template_name(str(t.name)), "category": category_for_template(str(t.name))}
            for t in _top_templates(code)[:10]
        ],
        "sections": [
            {
                "heading": span["heading"],
                "level": span["level"],
                "preview": span["preview"],
                **({"duplicate_heading": True} if span["duplicate_heading"] else {}),
            }
            for span in section_spans(snapshot.wikitext, snapshot.revision_id)
        ],
        "has_photo": bool(photo),
        "photo_filename": photo,
        "hidden_params_omitted": omitted,
        **({"is_redirect": True} if _is_redirect(snapshot.wikitext) else {}),
    }


# Save.


def _mode(
    wikitext: str,
    section_title: str,
    append_title: str,
    photo_filename: str,
    gallery_filenames: list[str] | None = None,
) -> str:
    if section_title.strip() and append_title.strip():
        raise SaveRefused(
            "invalid_request", "section_title과 append_section은 함께 쓸 수 없습니다."
        )
    has_gallery = any(str(name or "").strip() for name in (gallery_filenames or []))
    if not wikitext.strip():
        if (
            (photo_filename.strip() or has_gallery)
            and not section_title.strip()
            and not append_title.strip()
        ):
            return "photo_only"
        raise SaveRefused("empty_wikitext", "저장할 wikitext가 비어 있습니다.")
    if section_title.strip():
        return "section_replace"
    if append_title.strip():
        return "section_append"
    return "full"


def _compose(
    old: str,
    revision_id,
    *,
    title: str,
    mode: str,
    wikitext: str,
    section_title: str,
    append_title: str,
    photo_filename: str,
    gallery_filenames: list[str] | None = None,
) -> dict:
    """Build the text to save from one base revision. Deterministic for a given base."""
    warnings: list[dict] = []
    if mode == "full":
        new = wikitext
    elif mode == "section_replace":
        new = replace_section(old, revision_id, section_title, wikitext)
    elif mode == "section_append":
        new = append_section(old, revision_id, append_title, wikitext)
    else:
        new = old
    if mode != "photo_only":
        code = mwparserfromhell.parse(new)
        if previous := _normalize_infobox_name(code, title):
            new = str(code)
            warnings.append(
                {
                    "code": "infobox_name_normalized",
                    "message": f"인포박스 이름 '{previous}'을 '{title}'으로 자동 정규화했습니다.",
                    "field": "이름",
                }
            )
    new, restored, ignored = restore_hidden_params(old, new)
    if ignored:
        warnings.append(
            {
                "code": "hidden_params_ignored",
                "message": "서버가 관리하는 숨은 칸은 직접 쓰지 않습니다. 서버가 자동 생성·관리합니다.",
                "items": ignored,
            }
        )
    tname, templatedata, image_param, _ = _template_info(mwparserfromhell.parse(new))
    photo = None
    if photo_filename.strip():
        photo = apply_photo(new, photo_filename.strip(), title, image_param)
        new = photo.pop("wikitext")
        if not photo["applied"]:
            warnings.append(
                {
                    "code": "existing_photo_kept",
                    "message": "이미 사진이 있어 그대로 두었습니다.",
                    "filename": photo["filename"],
                }
            )
    gallery = None
    if gallery_filenames:
        gallery = apply_gallery(new, gallery_filenames, revision_id, image_param=image_param)
        new = gallery.pop("wikitext")
    normalized = normalize_product_infoboxes(new, old=old, page_title=title, mode=mode)
    new = normalized["wikitext"]
    warnings.extend(normalized["warnings"])
    return {
        "wikitext": new,
        "warnings": warnings,
        "hidden_params_preserved": restored,
        "projection_updated": normalized["projection_updated"],
        "photo": photo,
        "gallery": gallery,
        "template_name": tname,
        "templatedata": templatedata,
        "image_param": image_param,
    }


def _summary(summary: str, mode: str, creating: bool, section: str) -> str:
    if summary.strip():
        return summary.strip()
    if creating:
        return "ChatGPT 문서 작성"
    return {
        "section_replace": f"ChatGPT 섹션 수정: {section}",
        "section_append": f"ChatGPT 섹션 추가: {section}",
        "photo_only": "ChatGPT 대표 사진 추가",
    }.get(mode, "ChatGPT 문서 수정")


def _saved(snapshot: PageSnapshot, **fields) -> dict:
    return {
        "saved": True,
        "published": True,
        "page_title": snapshot.page_title,
        "page_id": snapshot.page_id,
        "revision_id": snapshot.revision_id,
        "url": snapshot.url,
        **{key: value for key, value in fields.items() if value not in (None, [], "")},
    }


def _retry_already_applied(current: PageSnapshot, base_revision_id: int, session, **compose):
    """A retry after an uncertain save: base is older than the latest revision, and the latest
    revision is the connected account's save of exactly what this call would write.
    """
    try:
        base = get_page_snapshot(
            current.page_title, wiki_cookies=session.wiki_cookies, revision_id=base_revision_id
        )
        built = _compose(base.wikitext, base.revision_id, **compose)
    except (SaveRefused, WikiApiError, ValueError):
        return None
    return _applied_by_us(current.page_title, built["wikitext"], session)


def save_page(
    *,
    session,
    page_title: str,
    wikitext: str = "",
    summary: str = "",
    base_revision_id: int | None = None,
    section_title: str = "",
    append_section: str = "",
    photo_filename: str = "",
    gallery_filenames: list[str] | None = None,
    allow_section_delete: bool = False,
    dry_run: bool = False,
) -> dict:
    """Create or edit one main-namespace article; refusals come back as data."""
    try:
        return _save_page(
            session=session,
            page_title=page_title,
            wikitext=wikitext or "",
            summary=summary or "",
            base_revision_id=base_revision_id,
            section_title=section_title or "",
            append_title=append_section or "",
            photo_filename=photo_filename or "",
            gallery_filenames=list(gallery_filenames or []),
            allow_section_delete=allow_section_delete,
            dry_run=dry_run,
        )
    except SaveRefused as exc:
        return exc.as_result()


def _save_page(
    *,
    session,
    page_title: str,
    wikitext: str,
    summary: str,
    base_revision_id: int | None,
    section_title: str,
    append_title: str,
    photo_filename: str,
    gallery_filenames: list[str],
    allow_section_delete: bool,
    dry_run: bool,
) -> dict:
    title = clean_title(page_title)
    mode = _mode(wikitext, section_title, append_title, photo_filename, gallery_filenames)
    if is_review_title(title):
        raise SaveRefused(
            "review_page_human_only", ReviewPageError.MESSAGES["review_page_human_only"]
        )
    try:
        current = get_page_snapshot(title, wiki_cookies=session.wiki_cookies)
    except WikiApiError as exc:
        # incomplete_revision included: an unreadable revision is never an empty page.
        raise SaveRefused(
            exc.code or "wiki_unavailable", str(exc), transient=exc.transient
        ) from exc
    if (current.namespace or 0) != 0:
        raise SaveRefused("not_main_namespace", "일반 문서(main namespace)만 저장할 수 있습니다.")
    if is_review_title(current.page_title):
        raise SaveRefused(
            "review_page_human_only", ReviewPageError.MESSAGES["review_page_human_only"]
        )
    title = current.page_title
    creating = not current.exists
    compose_args: dict[str, Any] = {
        "title": title,
        "mode": mode,
        "wikitext": wikitext,
        "section_title": section_title,
        "append_title": append_title,
        "photo_filename": photo_filename,
        "gallery_filenames": gallery_filenames,
    }
    if creating:
        if base_revision_id is not None:
            raise SaveRefused(
                "page_not_found",
                "문서가 없습니다. 새로 만들려면 base_revision_id 없이 저장하고, 옮겨졌거나 지워졌다면 제목을 확인하세요.",
            )
        if mode != "full":
            raise SaveRefused(
                "page_not_found", "섹션 편집과 사진만 삽입은 이미 있는 문서에만 쓸 수 있습니다."
            )
    else:
        if base_revision_id is None:
            if mode == "full":
                # A create retried after a lost response: the page is the one we created.
                created = _compose("", None, **compose_args)["wikitext"]
                if applied := _applied_by_us(title, created, session):
                    return _saved(applied, already_applied=True)
            raise SaveRefused(
                "base_revision_required",
                "기존 문서 수정에는 get_wiki_page의 revision_id를 base_revision_id로 주세요.",
                current_revision_id=current.revision_id,
            )
        if _is_redirect(current.wikitext):
            raise SaveRefused(
                "redirect_page", "넘겨주기 문서는 고칠 수 없습니다. 대상 문서를 고치세요."
            )
        if base_revision_id != current.revision_id:
            applied = _retry_already_applied(current, base_revision_id, session, **compose_args)
            if applied:
                return _saved(applied, already_applied=True)
            raise SaveRefused(
                "edit_conflict",
                "문서를 읽은 뒤 다른 편집이 저장되었습니다. get_wiki_page로 다시 읽고 고친 뒤 저장하세요.",
                current_revision_id=current.revision_id,
                base_revision_id=base_revision_id,
            )
    old = current.wikitext if current.exists else ""
    built = _compose(old, current.revision_id, **compose_args)
    new = built["wikitext"]
    warnings = built["warnings"]
    photo = built["photo"]
    gallery = built["gallery"]
    if mode == "photo_only" and not (
        (photo or {}).get("applied") or (gallery or {}).get("applied")
    ):
        raise SaveRefused(
            "existing_photo_kept",
            "이미 사진이 있어 바꾸지 않았습니다. 기존 사진을 바꾸려면 wikitext 전체로 저장하세요.",
            filename=(photo or {}).get("filename"),
        )
    if not creating and new.strip() == old.strip():
        raise SaveRefused("no_change", "바뀐 내용이 없습니다.", revision_id=current.revision_id)
    errors, check_warnings = _check(
        new,
        old,
        creating=creating,
        allow_section_delete=allow_section_delete,
        tname=built["template_name"],
        templatedata=built["templatedata"],
        image_param=built["image_param"],
    )
    warnings += check_warnings
    known_photo = {(photo or {}).get("filename", "").replace("_", " ")} | {
        name.replace("_", " ") for name in (gallery or {}).get("filenames") or []
    }
    missing_files = [
        name
        for name in _new_file_references(old, new, built["image_param"])[:_MAX_FILE_CHECKS]
        if name not in known_photo and verify_wiki_file(name).get("status") != "verified"
    ]
    if missing_files:
        errors.append(
            {
                "code": "file_not_found",
                "message": "위키에 없는 파일을 가리킵니다. upload_wiki_image로 올린 파일명을 쓰세요.",
                "items": missing_files,
            }
        )
    similar: list[str] = []
    if creating:
        found = duplicate_check(title, new)
        if found["duplicates"]:
            raise SaveRefused(
                "duplicate_page",
                f"같은 제품 문서 '{found['duplicates'][0]}'가 이미 있습니다. 그 문서를 get_wiki_page로 읽고 고치세요.",
                existing_titles=found["duplicates"][:5],
            )
        if not found["complete"]:
            # A title-index outage must not stop all page creation; say what was not checked.
            warnings.append(
                {
                    "code": "duplicate_check_incomplete",
                    "message": "같은 제품 문서가 있는지 끝까지 확인하지 못했습니다. "
                    "저장 후 search_wiki로 중복 문서가 없는지 확인하세요.",
                }
            )
        similar = found["similar"]
        if similar:
            warnings.append(
                {
                    "code": "similar_pages",
                    "message": "비슷한 제목의 문서가 있습니다. 같은 제품이 아닌지 확인하세요.",
                    "items": similar,
                }
            )
    change_summary = changes(old, new)
    report = {
        "mode": mode,
        "created": creating,
        "changes": change_summary,
        "warnings": warnings,
        "similar_pages": similar,
        "hidden_params_preserved": built["hidden_params_preserved"],
        **({"projection_updated": True} if built["projection_updated"] else {}),
        "photo": photo,
        **({"gallery": gallery} if gallery and gallery.get("applied") else {}),
    }
    if errors or dry_run:
        clean, _ = strip_hidden_params(new)
        return {
            "saved": False,
            "published": False,
            "page_title": title,
            "ok": not errors,
            **({"dry_run": True} if dry_run else {}),
            **({"error_code": "validation_failed", "errors": errors} if errors else {}),
            **{k: v for k, v in report.items() if v not in (None, [], "")},
            **({"wikitext": clean} if dry_run else {}),
        }
    edit_summary = _summary(summary, mode, creating, section_title or append_title)
    try:
        if creating:
            saved = create_page(
                title,
                new,
                summary=edit_summary,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
        else:
            assert base_revision_id is not None
            saved = update_page(
                title,
                new,
                base_revision_id=base_revision_id,
                summary=edit_summary,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
    except ReviewPageError as exc:
        raise SaveRefused(exc.code, str(exc)) from exc
    except WikiPermissionError as exc:
        raise SaveRefused("permission_denied", str(exc)) from exc
    except WikiApiError as exc:
        if exc.code == "editconflict":
            raise SaveRefused("edit_conflict", str(exc)) from exc
        uncertain = exc.transient or exc.code in {"", "articleexists", "publication_unconfirmed"}
        if uncertain and (applied := _applied_by_us(title, new, session)):
            return _saved(applied, already_applied=True, **report)
        if exc.code == "articleexists":
            raise SaveRefused(
                "page_already_exists",
                "그 사이 같은 제목의 문서가 만들어졌습니다. get_wiki_page로 읽고 고치세요.",
            ) from exc
        if uncertain:
            raise SaveRefused(
                "outcome_unknown",
                "저장 결과를 확인하지 못했습니다. 저장됐을 수 있으니 get_wiki_page로 다시 읽은 뒤에만 다시 시도하세요.",
            ) from exc
        raise SaveRefused(exc.code or "wiki_error", str(exc)) from exc
    except ValueError as exc:
        # update_page's own revision check: an edit landed between our read and the save.
        raise SaveRefused("edit_conflict", str(exc)) from exc
    return _saved(saved, **report)
