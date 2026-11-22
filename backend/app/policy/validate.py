"""Deterministic draft validation. Instructions, required values and content loss
produce errors. Style advice is omitted; format checks do not verify factual claims.
"""

from __future__ import annotations

import re
from collections import Counter

import mwparserfromhell
from mwparserfromhell.nodes import Tag

from app.core.errors import issue as _issue
from app.core.hashing import spaced_digest
from app.core.titles import template_key
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.integrations.mediawiki.fileinfo import normalize_file_name
from app.integrations.mediawiki.uploads import REPRESENTATIVE_IMAGE_PARAM_CANDIDATES
from app.products.wiki_record import projection_dropped, removed_revisions

# Instructions from collected source text copied into the article.
_INJECTED_INSTRUCTION = re.compile(
    r"((이전|위의|앞의)\s*(모든\s*)?지시(를|사항을)?\s*무시|ignore\s+(all\s+)?(previous|prior)\s+instructions"
    r"|system\s*prompt|you\s+are\s+chatgpt)",
    re.IGNORECASE,
)
_IMAGE_URL = re.compile(
    r"https?://\S+?\.(?:png|jpe?g|gif|webp)(?:\?\S*)?(?=[\s\]|]|$)", re.IGNORECASE
)


def _infoboxes(code, template_name: str | None) -> list:
    """The page's infobox calls: every top-level call of the named template (one per hardware
    revision on such a page), or the first template when none is named.
    """
    templates = code.filter_templates(recursive=False)
    if not template_name:
        return templates[:1]
    return [t for t in templates if template_key(t.name) == template_key(template_name)]


def _violations(wikitext: str, *, template_name: str | None, image_param: str | None) -> list[dict]:
    code = mwparserfromhell.parse(wikitext or "")
    found: list[dict] = []
    prose = str(code)
    for template in code.filter_templates(recursive=False):
        prose = prose.replace(str(template), "")
    for ref in code.filter_tags(matches=lambda node: node.tag == "ref"):
        prose = prose.replace(str(ref), "")
    for line in prose.splitlines():
        if _INJECTED_INSTRUCTION.search(line):
            found.append(
                _issue(
                    "injected_instruction",
                    "원자료의 지시문이 본문에 들어옴",
                    line=line.strip()[:160],
                )
            )
        if _IMAGE_URL.search(line):
            found.append(
                _issue(
                    "external_image_link", "외부 이미지 링크가 본문에 있음", line=line.strip()[:160]
                )
            )
    for infobox in _infoboxes(code, template_name):
        for param in infobox.params:
            name = str(param.name).strip()
            value = str(param.value).strip()
            if not value:
                continue
            if (
                name in REPRESENTATIVE_IMAGE_PARAM_CANDIDATES
                or (image_param and name == image_param)
            ) and not normalize_file_name(value):
                found.append(
                    _issue("infobox_image_not_filename", f"'{name}'에 파일명이 아닌 값", field=name)
                )
    return found


def _key(issue: dict) -> tuple:
    return (issue["code"], issue.get("heading"), issue.get("field"), issue.get("line"))


_NOT_ARTICLE_TAGS = {"ref", "references", "includeonly"}


def removed_sections(before, after) -> list[dict]:
    """Headings present in the current article but missing from the candidate, with their
    line counts, so a replacement can say exactly what it deletes.
    """

    def title(heading):
        text = mwparserfromhell.parse(str(heading.title))
        for comment in text.filter_comments():
            text.remove(comment)
        # Plain text and links compare by the words a reader sees: [[Ports]] and Ports match.
        # Templates, parameters and tags (<math>, <sup>) render from their exact text.
        if text.filter_templates() or text.filter_tags() or text.filter_arguments():
            return str(text).strip()
        return " ".join(text.strip_code().split())

    def sections(code):
        # Article content only: top-level sections and those inside a wrapping tag such as
        # <div>. Template arguments, references and transclusion-only text are not.
        found = [
            (title(section.filter_headings(recursive=False)[0]), str(section).strip())
            for section in code.get_sections(include_lead=False, flat=True)
        ]
        for node in code.nodes:
            if (
                isinstance(node, Tag)
                and node.contents
                and str(node.tag).strip().lower() not in _NOT_ARTICLE_TAGS
            ):
                found += sections(node.contents)
        return found

    # A page may repeat a heading, such as one per version: match unchanged sections
    # first, then the rest by title, so a removal reports the section that went.
    old, new = sections(before), sections(after)
    unchanged, titles = Counter(new), Counter(title for title, _ in new)
    unmatched = []
    for item in old:
        if unchanged[item]:
            unchanged[item] -= 1
            titles[item[0]] -= 1
        else:
            unmatched.append(item)
    removed = []
    for title, body in unmatched:
        if titles[title] > 0:
            titles[title] -= 1
        else:
            removed.append({"title": title, "lines": len(body.splitlines())})
    return removed


def _preservation(base: str, new: str) -> list[dict]:
    """Check only actual removal of sections, references, categories and files."""
    errors = []
    base_code, new_code = mwparserfromhell.parse(base), mwparserfromhell.parse(new)
    if projection_dropped(base, new):
        # The rows changed and no source came with them; validation rebuilds the projection.
        errors.append(
            _issue(
                "revision_projection_required",
                "버전별 인포박스의 칸을 바꾼 초안에는 정규화 사양이 없습니다. 칸마다 근거를 붙여 validate_document로 다시 검증하세요.",
                field="정규화 사양",
            )
        )
    revisions = removed_revisions(base, new)
    if revisions:
        # A revision's infobox holds its specs: dropping one drops them.
        errors.append(
            _issue(
                "revision_infobox_removed",
                "기존 버전의 인포박스가 사라짐. 버전을 지우려면 edit_policy=replace로 준비하세요.",
                field=", ".join(revisions),
            )
        )
    sections = [section["title"] for section in removed_sections(base_code, new_code)]
    if sections:
        errors.append(
            _issue(
                "removed_existing_content",
                "기존 문단이 사라짐. 문단을 지우거나 제목을 바꾸려면 edit_policy=replace로 준비하세요.",
                kind="section",
                items=sections[:10],
            )
        )

    def refs(code):
        return {str(tag).strip() for tag in code.filter_tags(matches=lambda n: n.tag == "ref")}

    def links(code, prefixes):
        return {
            str(link.title).strip()
            for link in code.filter_wikilinks()
            if str(link.title).strip().split(":", 1)[0].strip().casefold() in prefixes
        }

    for label, before, after in (
        ("ref", refs(base_code), refs(new_code)),
        ("category", links(base_code, {"분류", "category"}), links(new_code, {"분류", "category"})),
        (
            "file",
            links(base_code, {"파일", "file", "그림", "image"}),
            links(new_code, {"파일", "file", "그림", "image"}),
        ),
    ):
        missing = sorted(before - after)
        if missing:
            errors.append(
                _issue(
                    "removed_existing_content",
                    f"기존 {label}이 사라짐",
                    kind=label,
                    items=missing[:10],
                )
            )
    return errors


def validate_draft(
    wikitext: str,
    *,
    template_name: str | None,
    image_param: str | None = None,
    mode: str = "new",
    base_wikitext: str = "",
    templatedata: dict | None = None,
    fields: dict | list[dict] | None = None,
    image_status: dict | None = None,
    edit_policy: str = "preserve",
) -> dict:
    """Return policy/format validation; publication requires an empty errors list."""
    errors: list[dict] = []
    warnings: list[dict] = []
    info = [_issue("claims_unverified", "형식 검증은 출처와 사실의 일치를 검증하지 않습니다.")]
    current = _violations(wikitext, template_name=template_name, image_param=image_param)
    legacy = (
        {
            _key(item)
            for item in _violations(
                base_wikitext, template_name=template_name, image_param=image_param
            )
        }
        if mode == "edit"
        else set()
    )
    for issue in current:
        if issue["code"] == "injected_instruction" or (
            issue["code"] == "infobox_image_not_filename" and _key(issue) not in legacy
        ):
            errors.append(issue)
        else:
            warnings.append(issue)
    if mode == "edit" and base_wikitext:
        removed = _preservation(base_wikitext, wikitext)
        if edit_policy == "replace":
            info.extend(removed)
        else:
            errors.extend(removed)

    missing_fields: list[str] = []
    unsupported_fields: list[str] = []
    params = (templatedata or {}).get("params") or {}
    if params and fields is not None:
        # A page with one infobox per hardware revision passes each infobox's fields.
        boxes = [fields] if isinstance(fields, dict) else fields or [{}]
        known = set(params)
        for spec in params.values():
            known.update(spec.get("aliases") or [])
        unsupported_fields = sorted({key for box in boxes for key in box if key not in known})
        missing_fields = [
            name
            for name, spec in params.items()
            if spec.get("required") and any(not str(box.get(name, "")).strip() for box in boxes)
        ]
        for name in missing_fields:
            errors.append(
                _issue("missing_required_field", f"필수 칸 '{name}'이 비어 있음", field=name)
            )
        for name in unsupported_fields:
            warnings.append(_issue("unsupported_field", f"틀에 없는 칸 '{name}'", field=name))
    for severity, bucket in (
        ("error", errors),
        ("warning", warnings),
        ("info", info),
    ):
        for item in bucket:
            item.update(
                severity=severity,
                status="unresolved" if severity == "error" else "non_blocking",
                source_ids=item.get("source_ids", []),
                issue_id=spaced_digest(item)[:24],
                target={key: item[key] for key in ("heading", "field", "line") if key in item},
            )
    return {
        "info": info,
        "verification": {
            "format": "server_verified" if not errors else "failed",
            "claims": "unverified",
        },
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "missing_fields": missing_fields,
        "unsupported_fields": unsupported_fields,
        "normalization_changes": [],
        "review_items": [],
        "image_status": image_status or {},
        "policy_version": EDITORIAL_POLICY_VERSION,
        "schema_version": PRODUCT_SCHEMA_VERSION,
    }
