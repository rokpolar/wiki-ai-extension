"""초안 wikitext의 결정적 검증.

형식·필수값·금지 문단·잘못된 파일 링크처럼 규칙으로 판정할 수 있는 것만 errors/warnings로 낸다.
주장이 출처에 맞는지는 판정하지 않는다. 그런 항목은 review_items로 넘긴다.

새 문서(mode=new)는 위반을 오류로 본다. 기존 문서 수정(mode=edit)은 이번 편집으로 새로
생긴 위반만 오류로 보고, 원래 있던 위반은 경고로 남긴다 (레거시 문서를 막지 않기 위해).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re

import mwparserfromhell

from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.integrations.mediawiki.fileinfo import normalize_file_name

# 출처 플랫폼만을 주제로 한 문단 제목
_PLATFORM_HEADING = re.compile(
    r"(sff\s*갤(러리)?|디시(인사이드)?|dcinside|갤러리)\s*(에서(의)?\s*)?(언급|반응|평가|후기|여론)",
    re.IGNORECASE,
)
# 작업 지시가 제목이 된 경우 (예: "SFF 갤러리에서 찾아라")
_INSTRUCTION_HEADING = re.compile(r"(찾아라|조사하라|작성하라|정리하라|확인하라|찾아서|검색해)")
_GENERIC_ADVICE_HEADING = re.compile(
    r"(조립\s*(팁|요령|시\s*주의)|구매\s*(팁|가이드|요령)|선택\s*요령)"
)
# 본문에 남은 작성자 메모·작업 과정
_AUTHOR_NOTE = re.compile(
    r"(확인하지\s*못(했|하여|해)|확인되지\s*않아\s*기재|기재하지\s*않(는다|았다|음)|추가\s*조사\s*필요"
    r"|작성\s*지시|프롬프트|이\s*문서는\s*(ChatGPT|AI)|검색\s*결과(에\s*따르면|를\s*바탕)"
    r"|수집한\s*자료|생성\s*과정|TODO|FIXME)",
    re.IGNORECASE,
)
# 수집한 원문에 섞여 있던 지시문이 본문으로 들어온 경우
_INJECTED_INSTRUCTION = re.compile(
    r"((이전|위의|앞의)\s*(모든\s*)?지시(를|사항을)?\s*무시|ignore\s+(all\s+)?(previous|prior)\s+instructions"
    r"|system\s*prompt|you\s+are\s+chatgpt)",
    re.IGNORECASE,
)
_IMAGE_URL = re.compile(
    r"https?://\S+?\.(?:png|jpe?g|gif|webp)(?:\?\S*)?(?=[\s\]|]|$)", re.IGNORECASE
)
_RELATED_HEADINGS = frozenset({"관련 문서", "같이 보기", "관련 제품"})
_TRAILING = frozenset({"각주", "갤러리", "같이 보기", "외부 링크", "참고 자료", "출처"})
_SENTENCE_END = re.compile(r"[.!?다요음됨]\s|[.!?다요음됨]$")
_INFOBOX_VALUE_MAX = 80


def _issue(code: str, message: str, **extra) -> dict:
    return {"code": code, "message": message, **extra}


def _sections(code) -> list[tuple[str, str]]:
    out = []
    for section in code.get_sections(levels=[2, 3, 4], include_lead=False):
        headings = section.filter_headings(recursive=False)
        if not headings:
            continue
        title = headings[0].title.strip_code().strip()
        body = str(section)[len(str(headings[0])) :]
        out.append((title, body))
    return out


def _first_template(code, template_name: str | None):
    for template in code.filter_templates(recursive=False):
        name = str(template.name).strip()
        if not template_name or name.replace("_", " ").casefold() == template_name.casefold():
            return template
    return None


def _violations(wikitext: str, *, template_name: str | None, image_param: str | None) -> list[dict]:
    code = mwparserfromhell.parse(wikitext or "")
    found: list[dict] = []
    for title, body in _sections(code):
        if _PLATFORM_HEADING.search(title):
            found.append(
                _issue("platform_section", f"출처 플랫폼만 다루는 문단: '{title}'", heading=title)
            )
        if _INSTRUCTION_HEADING.search(title):
            found.append(
                _issue("instruction_in_heading", f"작업 지시가 제목이 됨: '{title}'", heading=title)
            )
        if _GENERIC_ADVICE_HEADING.search(title):
            found.append(
                _issue(
                    "generic_advice", f"제품과 무관할 수 있는 조언 문단: '{title}'", heading=title
                )
            )
        if title in _RELATED_HEADINGS:
            links = [
                str(link.title).strip() for link in mwparserfromhell.parse(body).filter_wikilinks()
            ]
            found.append(
                _issue("related_section", f"관련 문서 문단: '{title}'", heading=title, links=links)
            )
    prose = str(code)
    for template in code.filter_templates(recursive=False):
        prose = prose.replace(str(template), "")
    for ref in code.filter_tags(matches=lambda node: node.tag == "ref"):
        prose = prose.replace(str(ref), "")
    for line in prose.splitlines():
        if _AUTHOR_NOTE.search(line):
            found.append(
                _issue(
                    "author_note", "작성자 메모나 작업 과정이 본문에 있음", line=line.strip()[:160]
                )
            )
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
    infobox = _first_template(code, template_name)
    if infobox is not None:
        for param in infobox.params:
            name = str(param.name).strip()
            value = str(param.value).strip()
            if not value:
                continue
            if (
                name in {"사진", "대표사진", "대표 사진", "image", "photo", "썸네일"}
                or (image_param and name == image_param)
            ) and not normalize_file_name(value):
                found.append(
                    _issue("infobox_image_not_filename", f"'{name}'에 파일명이 아닌 값", field=name)
                )
            if _AUTHOR_NOTE.search(value):
                found.append(_issue("infobox_note", f"'{name}' 값에 작성자 메모", field=name))
            if "\n" in value or len(value) > _INFOBOX_VALUE_MAX:
                found.append(
                    _issue("infobox_long_value", f"'{name}' 값이 길거나 여러 줄", field=name)
                )
    return found


def _key(issue: dict) -> tuple:
    return (issue["code"], issue.get("heading"), issue.get("field"), issue.get("line"))


def _structure_warnings(wikitext: str) -> list[dict]:
    code = mwparserfromhell.parse(wikitext or "")
    warnings = []
    sections = _sections(code)
    titles = [title for title, _ in sections]
    if titles and titles[0] != "개요":
        warnings.append(_issue("structure", "첫 문단은 '개요'를 권장합니다.", heading=titles[0]))
    for title, body in sections:
        if title in _TRAILING or "{|" in body:
            continue
        text = mwparserfromhell.parse(body).strip_code().strip()
        if text and len(_SENTENCE_END.findall(text)) < 2 and "\n*" not in body:
            warnings.append(
                _issue(
                    "short_section",
                    f"'{title}' 문단이 짧습니다. 관련 문단에 합치세요.",
                    heading=title,
                )
            )
    return warnings


def _preservation(base: str, new: str) -> tuple[list[dict], list[dict]]:
    """사람이 쓴 출처·분류·파일이 사라졌는지와 재작성 비율."""
    errors, review = [], []
    base_code, new_code = mwparserfromhell.parse(base), mwparserfromhell.parse(new)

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
    ratio = difflib.SequenceMatcher(None, base, new).ratio()
    if ratio < 0.5:
        review.append(
            _issue(
                "broad_rewrite",
                f"기존 문서와 유사도 {ratio:.2f}. 범위를 확인하세요.",
                similarity=round(ratio, 2),
            )
        )
    return errors, review


def validate_draft(
    wikitext: str,
    *,
    template_name: str | None,
    image_param: str | None = None,
    mode: str = "new",
    base_wikitext: str = "",
    related: list[dict] | None = None,
    templatedata: dict | None = None,
    fields: dict | None = None,
    image_status: dict | None = None,
    edit_policy: str = "preserve",
) -> dict:
    """정책·형식 검증 결과. errors가 비어 있어야 게시할 수 있다."""
    errors: list[dict] = []
    warnings: list[dict] = []
    review: list[dict] = []
    info = [
        _issue("claims_need_source_review", "형식 검증은 출처와 사실의 일치를 검증하지 않습니다.")
    ]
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
    related_titles = {
        item.get("title")
        for item in related or []
        if item.get("relation_type") and item.get("evidence")
    }
    for issue in current:
        if issue["code"] == "related_section":
            unsupported = [link for link in issue["links"] if link not in related_titles]
            if not unsupported:
                continue
            issue = {
                **issue,
                "code": "unsupported_related",
                "links": unsupported,
                "message": "관계 유형과 근거가 없는 관련 문서 링크",
            }
        if issue["code"] == "generic_advice":
            review.append(issue)
            continue
        (warnings if _key(issue) in legacy else errors).append(issue)
    warnings.extend(_structure_warnings(wikitext))
    if mode == "edit" and base_wikitext:
        removed, rewrite = _preservation(base_wikitext, wikitext)
        if edit_policy == "replace_product":
            info.extend(removed + rewrite)
        else:
            errors.extend(removed)
            review.extend(rewrite)

    missing_fields: list[str] = []
    unsupported_fields: list[str] = []
    params = (templatedata or {}).get("params") or {}
    if params and fields is not None:
        known = set(params)
        for spec in params.values():
            known.update(spec.get("aliases") or [])
        unsupported_fields = sorted(key for key in fields if key not in known)
        missing_fields = [
            name
            for name, spec in params.items()
            if spec.get("required") and not str(fields.get(name, "")).strip()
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
        ("review_item", review),
        ("info", info),
    ):
        for item in bucket:
            item.update(
                severity=severity,
                status="unresolved" if severity in {"error", "review_item"} else "non_blocking",
                source_ids=item.get("source_ids", []),
                issue_id=hashlib.sha256(
                    json.dumps(item, sort_keys=True, ensure_ascii=False).encode()
                ).hexdigest()[:24],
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
        "review_items": review,
        "image_status": image_status or {},
        "policy_version": EDITORIAL_POLICY_VERSION,
        "schema_version": PRODUCT_SCHEMA_VERSION,
    }
