"""구조화 기록과 위키 revision을 잇고, 수동 편집이 있으면 stale로 표시한다."""

from __future__ import annotations

import json

import mwparserfromhell

from app.products.record import infobox_hash, normalize_record


def current_infobox(wikitext: str, template: str) -> dict[str, str]:
    for node in mwparserfromhell.parse(wikitext or "").filter_templates(recursive=False):
        name = str(node.name).strip().replace("_", " ")
        if name.split(":", 1)[-1].strip().casefold() == template.casefold():
            return {
                str(p.name).strip(): str(p.value).strip()
                for p in node.params
                if str(p.value).strip()
            }
    return {}


def stale_status(stored: dict, snapshot) -> dict:
    """위키가 기록한 뒤 바뀌었는지. 바뀌었으면 구조화 데이터로 덮어쓰지 않는다."""
    if not stored.get("wiki_title"):
        return {"stale": False, "reason": None}
    if not snapshot.exists:
        return {
            "stale": stored.get("wiki_revision_id") is not None,
            "reason": "page_missing" if stored.get("wiki_revision_id") is not None else None,
        }
    if stored.get("wiki_revision_id") is None:
        return {"stale": True, "reason": "page_now_exists"}
    if snapshot.revision_id == stored.get("wiki_revision_id"):
        return {"stale": False, "reason": None}
    normalized = normalize_record(stored["record"])
    live = infobox_hash(current_infobox(snapshot.wikitext, normalized["template"]))
    if live != stored.get("infobox_hash"):
        return {"stale": True, "reason": "infobox_edited_on_wiki"}
    return {"stale": False, "reason": "revision_changed_infobox_same"}


def matches_record_identity(wikitext: str, record: dict, normalized: dict) -> bool:
    """Compare explicit names/aliases, never fuzzy search candidates."""
    from app.products.normalize import identity_key

    if not normalized["ok"]:
        return False
    box = current_infobox(wikitext, normalized["template"])
    names = [(normalized.get("infobox_fields") or {}).get("이름", ""), *record.get("aliases", [])]
    return identity_key(box.get("이름", "")) in {identity_key(name) for name in names if name}


def revision_document_errors(wikitext: str, record: dict, normalized: dict) -> list[dict]:
    """Version-specific facts must not masquerade as common infobox facts."""
    if record.get("category") == "ram":
        from app.products.memory import SKU_PARAM

        expected = normalized["infobox_fields"].get(SKU_PARAM)
        actual = current_infobox(wikitext, normalized["template"]).get(SKU_PARAM)
        matches = True
        if expected or actual:
            try:
                matches = (
                    bool(actual) and bool(expected) and json.loads(actual) == json.loads(expected)
                )
            except (ValueError, TypeError):
                matches = False
        if not matches:
            return [
                {
                    "code": "memory_sku_mismatch",
                    "message": "SKU별 사양을 Record의 검증된 조합과 일치시켜 주세요.",
                    "field": SKU_PARAM,
                }
            ]
    if not record.get("revisions"):
        return []
    issues = []
    box = current_infobox(wikitext, normalized["template"])
    from app.products.infobox import template_params

    for key in set(template_params(record["category"])) - {"이름", "제조사", "사진"}:
        if box.get(key) and box[key] != normalized["infobox_fields"].get(key):
            issues.append(
                {
                    "code": "mixed_revision_infobox",
                    "message": "인포박스에는 공통 사양만 쓰고 차이는 버전별 문단에 기록하세요.",
                    "field": key,
                }
            )
    return issues


def revision_document_warnings(wikitext: str, record: dict) -> list[dict]:
    """Heading choices are advisory; version data remains subject to fact validation."""
    from app.products.normalize import identity_key

    headings = {
        identity_key(str(h.title)) for h in mwparserfromhell.parse(wikitext).filter_headings()
    }
    missing = [
        r["name"] for r in record.get("revisions", []) if identity_key(r["name"]) not in headings
    ]
    return (
        [
            {
                "code": "revision_sections_missing",
                "message": "버전별 제목을 권장합니다.",
                "revisions": missing,
            }
        ]
        if missing
        else []
    )
