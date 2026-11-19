"""Link structured records to Wiki revisions and mark manual edits as stale."""

from __future__ import annotations

from app.products.record import infobox_hash, normalize_record
from app.wikitext.infobox import infobox_params as current_infobox


def stale_status(stored: dict, snapshot) -> dict:
    """Detect Wiki changes since the record; do not overwrite changed pages with structured
    data.
    """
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


def linked_record_problem(wikitext: str, record: dict, normalized: dict):
    """First problem between a draft text and its linked, normalized Record, or None.

    Returns (error_code, errors): the identity check comes before version-section checks.
    Callers turn the code into their own response shape.
    """
    if not matches_record_identity(wikitext, record, normalized):
        return "product_draft_identity_conflict", []
    errors = revision_document_errors(wikitext, record, normalized)
    return (errors[0]["code"], errors) if errors else None


def revision_document_errors(wikitext: str, record: dict, normalized: dict) -> list[dict]:
    """Version-specific facts must not masquerade as common infobox facts."""
    if record.get("category") == "ram":
        from app.products.memory import SKU_PARAM, load_sku_rows

        expected = load_sku_rows(normalized["infobox_fields"].get(SKU_PARAM))
        actual = load_sku_rows(current_infobox(wikitext, normalized["template"]).get(SKU_PARAM))
        matches = expected == actual and expected is not None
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
    from app.products.projection import PARAMETER

    generated = {"이름", "제조사", "사진", PARAMETER, "문서 상태"}
    for key in set(template_params(record["category"])) - generated:
        if box.get(key) and box[key] != normalized["infobox_fields"].get(key):
            issues.append(
                {
                    "code": "mixed_revision_infobox",
                    "message": "인포박스에는 공통 사양만 쓰고 차이는 버전별 문단에 기록하세요.",
                    "field": key,
                }
            )
    return issues
